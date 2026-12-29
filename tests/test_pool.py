"""The Cards page's engine: filters, both-way search, and what you own.

Against the copied corpus, not a fixture: whether a half-remembered card is
found depends on the 35,000 cards it has to beat.
"""
import re
from pathlib import Path

import pytest

from decksmith import db, edit, manabox, pool as P, prices
from decksmith.pool import Filters, find

assert "decksmith-test-" in str(db.CORPUS_PATH)

SRC = Path(__file__).resolve().parent.parent / "webapp" / "src"


@pytest.fixture(scope="module")
def conn():
    return db.connect()


@pytest.fixture
def scratch():
    """A connection whose collection and deck edits are undone."""
    c = db.connect()
    rows = [tuple(r) for r in c.execute("SELECT * FROM main.collection_item")]
    yield c
    c.rollback()
    with c:
        c.execute("DELETE FROM main.collection_item")
        if rows:
            c.executemany(f"INSERT INTO main.collection_item VALUES ({','.join('?' * len(rows[0]))})", rows)


def oid(conn, name):
    return next(c.oid for c in P.pool(conn).cards if c.name == name)


def names(rows):
    return [r["name"] for r in rows]


# ------------------------------------------------------------- filters

def test_the_pool_is_every_playable_card_once(conn):
    p = P.pool(conn)
    assert len(p.cards) == len(p.by_oid) > 30_000
    assert P.pool(conn) is p, "rebuilt with nothing changed"


def test_prices_are_the_same_as_everywhere_else(conn):
    """The pool's one-pass prices against the subquery every other page uses."""
    for m in prices.MARKETS.values():
        fast = prices.cheapest(conn, m)
        some = [c.oid for c in P.pool(conn).cards[:400]]
        for o, v in conn.execute(
                f"SELECT c.oracle_id, {prices.cheapest_sql(m, 'c.oracle_id')} FROM card c"
                f" WHERE c.oracle_id IN ({','.join('?' * len(some))})", some):
            assert fast.get(o) == (v or None), o


def test_colours_mean_needs_nothing_else(conn):
    r = find(conn, f=Filters(colours="BG"))
    p = P.pool(conn)
    assert r["cards"] and all(p.by_oid[c["oracle_id"]].ci in (4, 16, 20) for c in r["cards"])
    assert "Sol Ring" not in names(r["cards"])
    assert "Sol Ring" in names(find(conn, f=Filters(colours="BGC"))["cards"])


def test_price_filter_and_chart_agree(conn):
    f = Filters(colours="BG", kind="creature", role="recursion", fmt="commander")
    every, cheap = find(conn, f=f), find(conn, f=Filters(**{**f.__dict__, "max_price": 5}))
    chart = every["prices"]
    assert cheap["prices"] == chart, "the chart must not change as you pick from it"
    assert sum(chart["counts"]) + chart["unpriced"] == every["total"]
    assert cheap["total"] == sum(chart["counts"][:P.CAPS.index(5) + 1])


@pytest.mark.parametrize("sort,key", [("price", 1), ("price_desc", -1)])
def test_price_order_puts_unpriced_last(conn, sort, key):
    r = find(conn, f=Filters(role="stax"), sort=sort)
    got = [c["price"] for c in r["cards"] if c["price"] is not None]
    assert got == sorted(got, reverse=key < 0)
    last = find(conn, f=Filters(role="stax"), sort=sort, offset=max(0, r["total"] - 5))
    if r["prices"]["unpriced"]:
        assert last["cards"][-1]["price"] is None


def test_every_set_offered_has_cards(conn):
    sets = P.pool(conn).sets
    assert "Modern Horizons 3" in {s["name"] for s in sets}
    assert "Modern Horizons 3 Tokens" not in {s["name"] for s in sets}
    r = find(conn, f=Filters(set_code="mh3"))
    assert r["total"] == next(s["cards"] for s in sets if s["code"] == "mh3")


def test_pages_do_not_overlap(conn):
    a, b = find(conn), find(conn, offset=P.PAGE)
    assert not {c["oracle_id"] for c in a["cards"]} & {c["oracle_id"] for c in b["cards"]}


# -------------------------------------------------------------- search

@pytest.mark.parametrize("typed,card", [
    ("rhystic study", "Rhystic Study"), ("ristic study", "Rhystic Study"),
    ("smothering tythe", "Smothering Tithe"), ("cyclonc rift", "Cyclonic Rift"),
    ("swords plowshares", "Swords to Plowshares"), ("bala ged sanctuary", None)])
def test_a_name_finds_the_card(conn, typed, card):
    got = names(find(conn, q=typed)["names"])
    assert got and (got[0] == card if card else "Bala Ged" in got[0])


# Typed from memory. Each is here because it found its card on 2026-12-29; the
# trial's misses are in plans/card-pool.md, not asserted as if they passed.
@pytest.mark.parametrize("typed,card", [
    ("draw a card unless they pay 1", "Rhystic Study"),
    ("opponents pay extra or i draw", "Rhystic Study"),
    ("creature that gets a card back from my graveyard", "Eternal Witness"),
    ("white one mana exile creature they gain life", "Swords to Plowshares"),
    ("kill all creatures four mana white", "Wrath of God"),
    ("free counterspell if you control commander", "Fierce Guardianship"),
    ("equipment draw two cards when creature dies", "Skullclamp"),
    ("destroy anything and they get a 3/3 beast", "Beast Within"),
    ("creatures cant attack unless they pay 2", "Propaganda")])
def test_a_description_finds_the_card(conn, typed, card):
    r = find(conn, q=typed)
    assert card in names(r["cards"])[:3] and not r["names"]


def test_a_named_card_shows_through_the_filters_and_says_why(conn):
    r = find(conn, q="dockside extortionist", f=Filters(fmt="commander"))
    assert r["names"][0]["name"] == "Dockside Extortionist"
    assert r["names"][0]["blocked"] == "Banned in Commander"


def test_a_described_card_that_is_banned_is_shown_apart(conn):
    r = find(conn, q="make treasures for each artifact opponents control",
             f=Filters(fmt="commander"))
    assert (r["hidden"]["name"], r["hidden"]["blocked"]) == ("Dockside Extortionist",
                                                             "Banned in Commander")
    assert "Dockside Extortionist" not in names(r["cards"])


def test_nonsense_says_it_did_badly(conn):
    r = find(conn, q="zzqx blorptang vv")
    assert r["weak"] and not r["names"]


@pytest.mark.parametrize("q", ["", " ", "%", "'", "(", "[a-", "1", "🂡", "a" * 500, "the", "*" * 90])
def test_odd_searches_do_not_break(conn, q):
    find(conn, q=q)


def test_matches_are_marked_and_the_text_is_whole(conn):
    r = find(conn, q="draw a card unless they pay 1")
    says = next(c for c in r["cards"] if c["name"] == "Rhystic Study")["says"]
    assert {s["t"] for s in says if s.get("hit")} >= {"draw", "unless"}
    assert "".join(s["t"] for s in says).startswith("Whenever an opponent casts a spell")


# --------------------------------------------------- owning and importing

CSV = "Name,Quantity,Foil\nSol Ring,2,foil\nRhystic Study,1,\nNot A Card At All,3,\n"


def test_import_previews_then_replaces(scratch):
    before = P.owned(scratch)
    seen = manabox.replace_collection(scratch, CSV, write=False)
    assert P.owned(scratch) == before, "a preview wrote"
    assert (seen["copies"], seen["cards"], seen["unmatched_names"]) == (3, 2, ["Not A Card At All"])
    assert seen["gone"] == len([o for o in before if o not in
                                (oid(scratch, "Sol Ring"), oid(scratch, "Rhystic Study"))])
    for _ in range(2):          # twice: the CLI's append doubled every count
        manabox.replace_collection(scratch, CSV, write=True)
        assert P.owned(scratch) == {oid(scratch, "Sol Ring"): 2, oid(scratch, "Rhystic Study"): 1}
    mine = find(scratch, f=Filters(owned="mine"))
    assert mine["total"] == mine["owned"] == 2 and mine["collection"] == 3


def test_a_manabox_wishlist_is_not_owned(scratch):
    """ManaBox's whole-collection export includes its lists."""
    head = "Name,Quantity,Binder Name,Binder Type\n"
    r = manabox.replace_collection(
        scratch, head + "Sol Ring,1,Box,binder\nRhystic Study,2,Wants,list\nCommand Tower,1,Meren,deck\n",
        write=True)
    assert r["on_lists"] == 2
    assert P.owned(scratch) == {oid(scratch, "Sol Ring"): 1, oid(scratch, "Command Tower"): 1}
    with pytest.raises(manabox.NotACollection, match="list"):
        manabox.replace_collection(scratch, head + "Rhystic Study,2,Wants,list\n", write=True)


@pytest.mark.parametrize("text", ["a,b\n1,2\n", "Name\n", "Name\nNot A Card At All\n", "nonsense"])
def test_a_file_with_no_cards_never_empties_the_collection(scratch, text):
    before = P.owned(scratch)
    with pytest.raises(manabox.NotACollection):
        manabox.replace_collection(scratch, text, write=True)
    assert P.owned(scratch) == before


def test_detail_lists_printings_with_the_playable_ones_first(conn):
    d = P.detail(conn, oid(conn, "Eternal Witness"))
    ok = [p["playable"] for p in d["printings"]]
    assert ok == sorted(ok, reverse=True)
    paid = [p["price"] for p in d["printings"] if p["playable"] and p["price"]]
    assert paid == sorted(paid) and paid[0] == P.pool(conn).by_oid[oid(conn, "Eternal Witness")].price["usd"]


def test_arena_decks_are_not_paper_copies(conn):
    arena = {r[0] for r in conn.execute("SELECT id FROM deck WHERE format IN ('historic', 'brawl')")}
    got = P.in_decks(conn, [c.oid for c in P.pool(conn).cards[:300]])
    assert not arena & {d["id"] for ds in got.values() for d in ds}


# ------------------------------------------------------------ the routes

def test_routes_refuse_what_they_do_not_know():
    from tests.test_web import client
    assert client.get("/api/cards?kind=wizard").status_code == 404
    assert client.get("/api/cards?role=nope").status_code == 404
    assert client.get("/api/cards?max=-1").status_code == 422
    assert client.post("/api/collection", json={"csv": ""}).status_code == 400
    assert client.post("/api/collection", json={"csv": "x,y\n1,2", "confirm": True}).status_code == 400
    assert len(client.get("/api/cards/sets").json()["sets"]) > 300


def test_the_page_offers_every_role_and_kind_the_engine_knows():
    src = (SRC / "lib" / "cardpool.ts").read_text()
    roles = re.search(r"ROLES = \[(.*?)\]", src, re.S)[1]
    from decksmith.roles import ROLES
    assert set(re.findall(r"'(\w+)'", roles)) == set(ROLES)
    kinds = re.search(r"KINDS.*?= \[(.*?)\]\n\n", src, re.S)[1]
    assert set(re.findall(r"\['(\w+)'", kinds)) == set(P.KINDS)
