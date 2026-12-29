"""The second road for card pictures (`decksmith/images.py`). No network: the
servers and DNS are replaced, because the outage it exists for will end."""
import os
import re
import time
from pathlib import Path

import pytest

from decksmith import db, images as IM

ID = "8ee443cc-e17a-493b-9c93-1f9e141a30e4"
JPEG = b"\xff\xd8\xff" + b"x" * 100
DOWN, UP = "40.160.72.110", "57.130.33.1"
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def relay(tmp_path, monkeypatch):
    monkeypatch.setenv("DECKSMITH_IMAGES", str(tmp_path))
    monkeypatch.setattr(IM, "_found", (0.0, []))
    monkeypatch.setattr(IM, "_resting", {})
    monkeypatch.setattr(IM, "_good", None)
    monkeypatch.setattr(IM, "_written", 0)
    monkeypatch.setattr(IM, "_local", lambda: [DOWN])
    monkeypatch.setattr(IM, "_ask", lambda region: [DOWN, UP])
    calls = []

    def get(ip, path):
        calls.append((ip, path))
        if ip != UP:
            raise ConnectionRefusedError
        return JPEG
    monkeypatch.setattr(IM, "_get", get)
    return calls


def test_a_dead_server_is_passed_over_then_left_alone(relay):
    assert IM.picture("normal", "front", ID) == JPEG
    assert [c[0] for c in relay] == [DOWN, UP]
    assert relay[0][1] == f"/normal/front/8/e/{ID}.jpg"
    IM.picture("art_crop", "front", ID)
    assert [c[0] for c in relay] == [DOWN, UP, UP]


def test_a_saved_picture_asks_nobody(relay):
    IM.picture("normal", "front", ID)
    n = len(relay)
    assert IM.picture("normal", "front", ID) == JPEG and len(relay) == n


def test_other_regions_are_not_looked_up_while_the_near_server_works(relay, monkeypatch):
    monkeypatch.setattr(IM, "_local", lambda: [UP])
    monkeypatch.setattr(IM, "_ask", lambda r: pytest.fail("asked DNS for nothing"))
    assert IM.picture("normal", "front", ID) == JPEG


def test_nobody_answering_says_so_and_saves_nothing(relay, monkeypatch, tmp_path):
    monkeypatch.setattr(IM, "_ask", lambda region: [])
    with pytest.raises(IM.Unavailable):
        IM.picture("normal", "front", ID)
    assert not list(tmp_path.rglob("*.*"))


def test_a_private_address_is_never_dialled(relay, monkeypatch):
    monkeypatch.setattr(IM, "_local", lambda: ["127.0.0.1"])
    monkeypatch.setattr(IM, "_ask", lambda region: ["10.0.0.5", "169.254.169.254", "nonsense"])
    with pytest.raises(IM.Unavailable):
        IM.picture("normal", "front", ID)
    assert not relay


@pytest.mark.parametrize("size,face,sid", [
    ("png", "front", ID), ("..", "front", ID), ("normal", "side", ID),
    ("normal", "front", "../../etc/passwd"), ("normal", "front", ID + "\n"),
    ("normal", "front", ID.upper())])
def test_only_a_card_picture_can_be_asked_for(relay, size, face, sid):
    assert IM.picture(size, face, sid) is None and not relay


def test_the_sweep_drops_the_longest_unread_first(relay, tmp_path):
    d = tmp_path / "normal" / "front"
    d.mkdir(parents=True)
    for i in range(10):
        (d / f"{i}.jpg").write_bytes(b"x" * 100)
        os.utime(d / f"{i}.jpg", (time.time() - 1000 + i,) * 2)
    (tmp_path / "keep.txt").write_text("not ours")
    assert IM.sweep(cap=500) == 6
    assert sorted(p.name for p in d.iterdir()) == ["6.jpg", "7.jpg", "8.jpg", "9.jpg"]
    assert (tmp_path / "keep.txt").exists()


def test_the_route(relay):
    from tests.test_web import app, client, TestClient
    sid = db.connect().execute("SELECT scryfall_id FROM printing LIMIT 1").fetchone()[0]
    r = client.get(f"/api/card-image/normal/front/{sid}")
    assert (r.status_code, r.content, r.headers["content-type"]) == (200, JPEG, "image/jpeg")
    assert "private" in r.headers["cache-control"]
    n = len(relay)
    unknown = "00000000-0000-0000-0000-000000000000"
    assert client.get(f"/api/card-image/normal/front/{unknown}").status_code == 404
    assert client.get(f"/api/card-image/png/front/{sid}").status_code == 404
    assert TestClient(app).get(f"/api/card-image/normal/front/{sid}").status_code == 401
    assert len(relay) == n


def test_the_page_recognises_every_picture_address_we_store():
    """`lib/images.ts` finds Scryfall addresses by shape. If the shape changed,
    the relay would silently never be asked."""
    src = (ROOT / "webapp/src/lib/images.ts").read_text()
    rx = re.compile(re.search(r"SCRYFALL = /(.*)/\n", src)[1].replace(r"\/", "/"))
    urls = [r[0] for r in db.connect().execute(
        "SELECT image_normal FROM printing WHERE image_normal IS NOT NULL")]
    assert len(urls) > 100_000 and all(rx.match(u) for u in urls)
    assert all(rx.match(u.replace("/normal/", "/art_crop/")) for u in urls[:100])
