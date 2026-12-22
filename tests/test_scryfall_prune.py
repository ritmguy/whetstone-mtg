"""Old Scryfall dumps are deleted, and only those, and only after a good load.

`data/raw` also holds the paid batches' card mappings, which nothing can fetch
again, so most of this file is about what must still be there afterwards.
"""
from pathlib import Path

import pytest

from decksmith import cli, db, metagame, predicates, scryfall

KEEP = ["batch-msgbatch_01.json", "cs_variants.json", "17lands-cards-2026-10-16.csv",
        "default_cards-test.jsonl.gz", "default_cards-2026-12-01.jsonl.gz.bak",
        "default_cards-2026-12-01.json"]


def _raw(tmp_path, *names) -> Path:
    for n in names:
        (tmp_path / n).write_bytes(b"12345")
    return tmp_path


def _left(raw: Path) -> set[str]:
    return {p.name for p in raw.iterdir()}


def test_only_older_dumps_of_the_same_kind_go(tmp_path):
    stay = [*KEEP, "default_cards-2026-12-10.jsonl.gz", "oracle_cards-2026-12-01.jsonl.gz"]
    raw = _raw(tmp_path, *stay, "default_cards-2026-12-09.jsonl.gz",
               "default_cards-2026-08-31.jsonl.gz", "default_cards-2026-12-08.jsonl.part")
    assert scryfall.prune(raw / "default_cards-2026-12-10.jsonl.gz") == (3, 15)
    assert _left(raw) == set(stay)


def test_a_newer_dump_is_never_deleted(tmp_path):
    names = ["oracle_cards-2026-12-09.jsonl.gz", "oracle_cards-2026-12-10.jsonl.gz"]
    raw = _raw(tmp_path, *names)
    assert scryfall.prune(raw / names[0]) == (0, 0)
    assert _left(raw) == set(names)


def test_a_path_that_is_not_a_dated_dump_deletes_nothing(tmp_path):
    raw = _raw(tmp_path, *KEEP, "default_cards-2026-12-01.jsonl.gz")
    before = _left(raw)
    assert scryfall.prune(raw / "default_cards.jsonl.gz") == (0, 0)
    assert _left(raw) == before


def test_the_pattern_matches_what_download_writes(tmp_path, monkeypatch):
    """Rename the dump in `download` alone and pruning would silently stop."""
    monkeypatch.setattr(scryfall, "RAW_DIR", tmp_path)
    monkeypatch.setattr(scryfall, "bulk_index", lambda: {
        k: {"updated_at": "2026-12-10T22:06:29+00:00"} for k in ("oracle_cards", "default_cards")})
    for kind in ("oracle_cards", "default_cards"):
        _raw(tmp_path, f"{kind}-2026-12-10.jsonl.gz")      # cached: no network
        path, _ = scryfall.download(kind)
        assert scryfall._DUMP.fullmatch(path.name)
        assert scryfall._DUMP.fullmatch(path.with_suffix(".part").name)


def test_a_file_that_will_not_go_does_not_fail_the_job(tmp_path, monkeypatch, capsys):
    raw = _raw(tmp_path, "oracle_cards-2026-12-09.jsonl.gz", "oracle_cards-2026-12-10.jsonl.gz")

    def refuse(self, *a, **k):
        raise PermissionError("read-only")
    monkeypatch.setattr(Path, "unlink", refuse)
    assert scryfall.prune(raw / "oracle_cards-2026-12-10.jsonl.gz") == (0, 0)
    assert "could not delete oracle_cards-2026-12-09" in capsys.readouterr().out


@pytest.mark.parametrize("job, kind, loader", [
    ("oracle", "oracle_cards", "ingest_oracle"),
    ("printings", "default_cards", "ingest_printings")])
@pytest.mark.parametrize("loads", [True, False])
def test_the_nightly_job_prunes_only_after_a_good_load(
        job, kind, loader, loads, tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    old, new = (f"{kind}-2026-12-{d}.jsonl.gz" for d in ("09", "10"))
    _raw(raw, old, new)

    def load(conn, path):
        if not loads:
            raise EOFError("truncated dump")
        return 1
    monkeypatch.setattr(db, "CORPUS_PATH", tmp_path / "corpus.sqlite")
    monkeypatch.setattr(scryfall, "download",
                        lambda k, force=False: (raw / new, "2026-12-10T22:00:00+00:00"))
    monkeypatch.setattr(scryfall, loader, load)
    monkeypatch.setattr(predicates, "refresh_creature_types", lambda: "stubbed")
    monkeypatch.setattr(metagame, "reresolve",
                        lambda conn: {"names_fixed": 0, "names_repointed": 0})
    if loads:
        assert cli.main(["ingest", job]) == 0
        assert _left(raw) == {new}
    else:
        with pytest.raises(EOFError):
            cli.main(["ingest", job])
        assert _left(raw) == {old, new}
