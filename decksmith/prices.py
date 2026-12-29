"""Which market a price is read from, and for whom.

Scryfall carries three markets on every printing, and `printing` has stored
all three since the first ingest: `price_usd` (TCGplayer), `price_eur`
(Cardmarket) and `price_tix` (MTGO). Until 2026-12-10 every price the engine
showed was TCGplayer dollars, read at 13 sites in 9 modules that each named
`price_usd` themselves. The repo going public made that a pod-in-Europe
problem (plans/regional-settings.md), and Chris chose a market PER MEMBER.

Measured 2026-12-10 on the live corpus, of the 15,151 cards in real decks
(tournament, precon and member), 99.4% have a USD price and 99.4% a EUR one,
so euros are as measurable as dollars. MTGO tix reach 87.4% of all playable
cards and are left out until someone asks (D1): `MARKETS` is where they go.

No conversion. A euro figure here is what Cardmarket sells the card for, not
a dollar price times an exchange rate: a converted number would be a guess at
a market nobody measured, and the engine does not print guesses.

The one rule this module does NOT own is paper existence:
`mechanics._OBTAINABLE` asks "does any printing have a USD price", which means
"can this be bought in paper at all", not "what does it cost you". It stays on
USD whatever market a member reads (D4).
"""
from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class Market:
    key: str        # what a member's `user_meta.price_market` holds
    col: str        # the `printing` column
    symbol: str
    code: str       # ISO 4217, for the model: "prices are in EUR"
    name: str       # what a player calls the currency
    source: str     # whose prices they are
    foil: str | None = None     # its foil column; Cardmarket's is not stored

    def money(self, v: float | None, places: int = 2) -> str:
        """`$1.35`, `€1,250`: the symbol first, as both markets print it."""
        if v is None:
            return "no price"
        return f"{self.symbol}{v:,.{places}f}"

    def describe(self) -> str:
        """For a prompt: "Cardmarket's, in euros (EUR)"."""
        return f"{self.source}'s, in {self.name} ({self.code})"

    def payload(self) -> dict:
        """What the API's base payload carries, so the page never writes `$`."""
        return {"market": self.key, "symbol": self.symbol, "code": self.code,
                "name": self.name, "source": self.source}


MARKETS: dict[str, Market] = {
    "usd": Market("usd", "price_usd", "$", "USD", "US dollars", "TCGplayer",
                  "price_usd_foil"),
    "eur": Market("eur", "price_eur", "€", "EUR", "euros", "Cardmarket"),
}
USD = MARKETS["usd"]
KEY = "price_market"
ENV = "DECKSMITH_PRICE_MARKET"


def get(key: str | None) -> Market | None:
    return MARKETS.get((key or "").strip().lower())


def default() -> Market:
    """The server's default, for members who never chose and for work that
    belongs to no member. An unknown value reads as dollars, failing safe the
    way `DECKSMITH_SIGNUP` does: a typo must not take every price away."""
    return get(os.environ.get(ENV)) or USD


def market(conn: sqlite3.Connection) -> Market:
    """The market of whoever `main` is. A connection with no member on it --
    `connect_corpus` for ingest, `connect_shared`'s empty user -- has no
    choice to read, so it gets the default."""
    try:
        row = conn.execute("SELECT value FROM main.user_meta WHERE key=?",
                           (KEY,)).fetchone()
    except sqlite3.OperationalError:            # no user_meta: not a member
        row = None
    return (get(row[0]) if row else None) or default()


def of_member(name: str) -> Market:
    """A member's market from their file alone -- no corpus, no migration --
    the way `auth` reads a session check: every API answer carries it
    (`web/app.py` `_base`), and `db.connect` would ATTACH the 600MB corpus to
    read one row. A name with no file gets the default."""
    from . import db
    try:
        path = db.user_path(name)
    except SystemExit:
        return default()
    if not path.exists():
        return default()
    conn = sqlite3.connect(path)
    try:
        return market(conn)
    finally:
        conn.close()


def choose(conn: sqlite3.Connection, key: str) -> Market:
    """Record a member's market. Raises ValueError on one this module does not
    know, rather than storing a value `market()` would silently ignore."""
    m = get(key)
    if m is None:
        raise ValueError(f"unknown price market {key!r}: "
                         f"one of {', '.join(MARKETS)}")
    conn.execute("INSERT OR REPLACE INTO main.user_meta (key, value) VALUES (?, ?)",
                 (KEY, m.key))
    conn.commit()
    return m


# Printings no tournament and few tables accept as the card: gold-bordered
# World Championship and Pro Tour decks, the square-cornered Collectors'
# Editions, 30th Anniversary's own back, oversized display cards. Until
# 2026-12-29 `MIN` took them like any other, so Eternal Witness cost $1.13 (a
# gold-bordered 2004 deck) where the cheapest playable copy was $1.59, and
# Gaea's Cradle $311 against $1,724. In the 2026-12-10 dump that was 233
# cards in dollars and 274 in euros, plus the 11 below.
#
# Scryfall's per-printing `legalities` cannot say this: it is the CARD's, and
# calls a gold-bordered Island legal. `set_type` memorabilia, a gold border
# and `oversized` can. They are a list here rather than a column because
# migrations only run with an ingest, and a price query naming a column that
# arrives overnight fails on every page until then. `ingest printings` checks
# each dump against `is_playable` and names any set this list is missing.
UNPLAYABLE_SETS = (
    "30a", "ced", "cei", "ptc",
    "wc97", "wc98", "wc99", "wc00", "wc01", "wc02", "wc03", "wc04",
    "o90p", "oafc", "oafr", "oc13", "oc14", "oc15", "oc16", "oc17", "oc18",
    "oc19", "oc20", "oc21", "ocm1", "ocmd", "olep", "olgc", "omic", "ovnt",
    "ovoc", "pcel", "pcmd", "phel", "pmic", "ppc1", "tbth", "tdag", "tfth",
    "thp1", "thp2", "thp3", "xana",
)
# Oversized cards inside sets that are otherwise ordinary: `set/number`.
OVERSIZED = (
    "p09/60", "p09/131", "p09/146", "p09/178", "p10/4★", "p10/35", "p10/76",
    "p10/223", "p11/8", "p11/96", "tclb/0",
)


def is_playable(set_code: str | None, number: str | None) -> bool:
    return (set_code not in UNPLAYABLE_SETS
            and f"{set_code}/{number}" not in OVERSIZED)


def playable_sql(alias: str) -> str:
    """`is_playable` as an SQL condition on a `printing` row. The COALESCEs
    keep a row with no set on record: unknown is not unplayable. Every value
    is a constant from this module, so there is nothing to bind."""
    def q(vals):
        return ",".join(f"'{v}'" for v in vals)
    return (f"(COALESCE({alias}.set_code, '') NOT IN ({q(UNPLAYABLE_SETS)})"
            f" AND COALESCE({alias}.set_code || '/' || {alias}.collector_number, '')"
            f" NOT IN ({q(OVERSIZED)}))")


def cheapest_sql(m: Market, oid: str, table: str = "corpus.printing",
                 alias: str = "pr") -> str:
    """The cheapest PLAYABLE printing's price in market `m`, as a scalar
    subquery on `oid` (an SQL expression). A card whose only priced printing
    is unplayable has no price: "no price" is true and $599 for a Mox Jet
    nobody can sleeve is not. `> 0`: the code said `> 0` at
    some sites and `IS NOT NULL` at others, and on 2026-12-10 no printing held
    a price of exactly 0 in either market, so they were the same rule spelled
    twice. `m.col` comes from `MARKETS`, never from a request."""
    return (f"(SELECT MIN({alias}.{m.col}) FROM {table} {alias}"
            f" WHERE {alias}.oracle_id = {oid} AND {alias}.{m.col} > 0"
            f" AND {playable_sql(alias)})")


def cheapest(conn: sqlite3.Connection, m: Market) -> dict[str, float]:
    """`cheapest_sql` for every card at once: oracle_id -> price. One pass over
    `printing` instead of a subquery a card, for the pool, which holds the
    answer in memory (`pool.py`)."""
    return dict(conn.execute(
        f"SELECT pr.oracle_id, MIN(pr.{m.col}) FROM printing pr WHERE pr.{m.col} > 0"
        f" AND {playable_sql('pr')} GROUP BY pr.oracle_id"))


def printings(conn: sqlite3.Connection, oid: str) -> list[dict]:
    """Every printing of a card with its price in the member's market: copies
    you can play first, then cheapest first, unpriced last."""
    m = market(conn)
    rows = [dict(r) for r in conn.execute(
        f"""SELECT pr.scryfall_id, pr.set_code, pr.set_name, pr.collector_number,
                   pr.rarity, SUBSTR(pr.released_at, 1, 4) AS year,
                   NULLIF(pr.{m.col}, 0) AS price,
                   {f"NULLIF(pr.{m.foil}, 0)" if m.foil else "NULL"} AS foil,
                   {playable_sql('pr')} AS playable
            FROM printing pr WHERE pr.oracle_id=?""", (oid,))]
    for r in rows:
        r["playable"] = bool(r["playable"])
    rows.sort(key=lambda r: (not r["playable"], r["price"] is None, r["price"] or 0,
                             r["foil"] is None, r["foil"] or 0, r["set_name"] or ""))
    return rows


def carried(d: dict | None) -> Market:
    """The market a dict says it was priced in: a finding's evidence, Brew's
    fill state. No `market` key means dollars -- everything stored before
    2026-12-10 was, and `audit` still leaves the key off a dollar finding so
    a dollar member's stored evidence does not change."""
    return get((d or {}).get("market")) or USD
