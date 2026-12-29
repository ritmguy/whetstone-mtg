"""ManaBox CSV import.

ManaBox exports carry binders, lists AND decks in one file, distinguished by
`Binder Type`. Physical cards live in exactly one place, so every row becomes a
collection_item; rows whose Binder Type is 'deck' ALSO materialise a deck, which
is then a view over cards you own.

Joins on `Scryfall ID` -> printing.scryfall_id, and falls back to the shared
name resolver (`names.py`) for a row whose ID the corpus does not hold. No
fuzzy matching.

**Only playable cards, on BOTH paths** (2026-09-15, `plans/sweep-fixes.md`
D2). The name fallback was a `dict()` over every row of `card`, tokens and art
cards included, where the last row of a duplicated name won: measured on the
38k corpus, 47 names -- `Ajani's Pridemate`, `Champion of Wits`, `Blink` --
landed on a token or art card although a real card holds the name. And the ID
path took any printing: 6,771 printings in the corpus belong to a token,
emblem, art card or Jumpstart divider, and ManaBox users do scan their tokens.
An ID that names a non-playable is refused outright rather than retried by
name, because by name a Tarmogoyf TOKEN is Tarmogoyf -- the collection would
claim a card the box does not hold.

**Decks get ids from `edit._next_deck_id`**, not the rowid. A plain INSERT
hands a deleted deck's id to the next one, and the Ask tab scopes its
conversation by deck id (see that function for the session it cost).
"""
from __future__ import annotations

import csv
import io
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import names
from .names import _NOT_PLAYABLE

FINISH = {"normal": "normal", "foil": "foil", "etched": "etched"}


def _b(v: str | None) -> int:
    return 1 if (v or "").strip().lower() == "true" else 0


def _f(v: str | None):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


# What other collection apps call the columns ManaBox names. The match is on
# the lowercased header; the first present wins.
_COLS = {
    "name": ("name", "card name", "card"),
    "quantity": ("quantity", "count", "qty", "amount"),
    "id": ("scryfall id", "scryfall_id", "scryfallid"),
    "finish": ("foil", "finish", "printing"),
    "condition": ("condition",), "language": ("language",),
    "price": ("purchase price", "price bought"),
    "currency": ("purchase price currency",),
    "binder": ("binder name",), "binder_type": ("binder type",),
    "misprint": ("misprint",), "altered": ("altered", "alter"),
}


class NotACollection(ValueError):
    """The file has no card names, or no card the corpus knows. Raised rather
    than read as an empty collection: the web import REPLACES (card-pool D2),
    and replacing with nothing is deleting."""


def read(conn: sqlite3.Connection, fh) -> tuple[list[tuple], dict, list[str]]:
    """Rows of a CSV as (columns for `collection_item`), the counts, and the
    names nothing matched. Writes nothing, so the web can preview (D2)."""
    idx = names.index(conn)
    stats = {"rows": 0, "cards": 0, "matched_id": 0, "matched_name": 0,
             "not_playable": 0, "unmatched": 0, "on_lists": 0}
    unmatched: list[str] = []
    items: list[tuple] = []
    reader = csv.DictReader(fh)
    heads = {(h or "").strip().lower(): h for h in (reader.fieldnames or [])}
    col = {k: next((heads[n] for n in ns if n in heads), None) for k, ns in _COLS.items()}
    if not col["name"] and not col["id"]:
        raise NotACollection("That file has no column of card names.")

    rows = list(reader)
    # scryfall_id -> (oracle_id, playable); a name fallback for rows that miss.
    # Only the file's own ids: mapping every printing took 1.3-4.9s for a
    # four-row file (2026-12-29), and the web asks twice, to preview and import.
    p2o: dict[str, tuple[str, bool]] = {}
    ids = sorted({(r.get(col["id"]) or "").strip() for r in rows} - {""}) if col["id"] else []
    for i in range(0, len(ids), 900):
        some = ids[i:i + 900]
        for sid, oid, layout in conn.execute(
                f"""SELECT p.scryfall_id, p.oracle_id, c.layout FROM printing p
                    JOIN card c ON c.oracle_id = p.oracle_id
                    WHERE p.scryfall_id IN ({",".join("?" * len(some))})""", some):
            p2o[sid] = (oid, layout not in _NOT_PLAYABLE)

    for r in rows:
        def at(k):
            return (r.get(col[k]) or "").strip() if col[k] else ""
        name, sid = at("name"), at("id")
        if not name and not sid:
            continue
        stats["rows"] += 1
        try:
            qty = int(float(at("quantity") or 1))
        except ValueError:
            qty = 1
        if qty < 1:
            continue                        # a wanted card, or one traded away
        if at("binder_type").lower() == "list":
            # ManaBox's whole-collection export carries its LISTS too, and its
            # own guide says those are "wishlists, buylists, etc": cards wanted,
            # not owned. Counted, they made a wishlist free in Upgrades.
            stats["on_lists"] += qty
            continue
        oid, playable = p2o.get(sid, (None, True))
        if oid and not playable:
            stats["not_playable"] += 1
            unmatched.append(name)
            continue
        if oid:
            stats["matched_id"] += 1
        else:
            # Split cards export as one face; the resolver reads faces.
            oid = names.resolve_in(idx, name)
            if oid:
                stats["matched_name"] += 1
            else:
                stats["unmatched"] += 1
                unmatched.append(name)
                continue
        items.append((sid or None, oid, qty,
                      FINISH.get(at("finish").lower(), at("finish") or None),
                      at("condition") or None, at("language") or None,
                      _f(at("price")), at("currency") or None,
                      at("binder") or None, at("binder_type") or None,
                      _b(at("misprint")), _b(at("altered"))))
        stats["cards"] += qty
    return items, stats, unmatched


def _insert(conn: sqlite3.Connection, items: list[tuple], batch: str, now: str) -> None:
    conn.executemany("""
        INSERT INTO collection_item (scryfall_id, oracle_id, quantity,
          finish, condition, language, purchase_price, purchase_currency,
          binder_name, binder_type, is_misprint, is_altered, source,
          import_batch, imported_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [(*it, "manabox", batch, now) for it in items])


def _held(rows) -> dict[str, int]:
    out: dict[str, int] = {}
    for oid, n in rows:
        out[oid] = out.get(oid, 0) + n
    return out


def replace_collection(conn: sqlite3.Connection, text: str, write: bool) -> dict:
    """What importing `text` changes, and with `write`, the import.

    It REPLACES the collection (card-pool D2): an export is the whole box, and
    `import_csv` adding to what was there doubled every count the second time
    it ran. `decks` stay as they are. All or nothing, in one transaction.
    """
    items, stats, unmatched = read(conn, io.StringIO(text.lstrip("\ufeff"), newline=""))
    if not items:
        raise NotACollection(
            "Every card in that file is on a ManaBox list, not in a binder. Lists are for "
            "cards you want, so they aren't counted as owned." if stats["on_lists"] else
            "None of the cards in that file were recognised.")
    before = _held(conn.execute("SELECT oracle_id, quantity FROM main.collection_item"
                                " WHERE oracle_id IS NOT NULL"))
    after = _held((it[1], it[2]) for it in items)
    gone = [o for o in before if o not in after]
    marks = ",".join("?" * min(len(gone), 900))
    lost = [r[0] for r in conn.execute(
        f"SELECT name FROM card WHERE oracle_id IN ({marks}) ORDER BY edhrec_rank IS NULL,"
        " edhrec_rank LIMIT 12", gone[:900])] if gone else []
    out = {"copies": stats["cards"], "cards": len(after),
           "copies_before": sum(before.values()), "cards_before": len(before),
           "new": sum(1 for o in after if o not in before), "gone": len(gone),
           "gone_names": lost,
           "changed": sum(1 for o, n in after.items() if o in before and before[o] != n),
           "on_lists": stats["on_lists"],
           "unmatched": len(unmatched), "unmatched_names": unmatched[:20],
           "written": write}
    if write:
        with conn:
            conn.execute("DELETE FROM main.collection_item")
            _insert(conn, items, uuid.uuid4().hex[:12],
                    datetime.now(timezone.utc).isoformat())
    return out


def import_csv(conn: sqlite3.Connection, path: str | Path) -> dict:
    path = Path(path)
    now = datetime.now(timezone.utc).isoformat()

    from .edit import _next_deck_id
    with open(path, encoding="utf-8-sig", newline="") as fh:
        items, stats, unmatched = read(conn, fh)
    stats["decks"] = 0
    _insert(conn, items, uuid.uuid4().hex[:12], now)
    decks: dict[str, list[tuple[str, int]]] = {}
    for it in items:
        if (it[9] or "").lower() == "deck":
            decks.setdefault(it[8] or "Untitled", []).append((it[1], it[2]))

    for deck_name, cards in decks.items():
        did = _next_deck_id(conn)
        conn.execute(
            "INSERT INTO deck (id, name, format, source, source_ref, created_at,"
            " updated_at) VALUES (?,?,?,?,?,?,?)",
            (did, deck_name, "commander", "manabox", str(path.name), now, now))
        merged: dict[str, int] = {}
        for oid, n in cards:
            merged[oid] = merged.get(oid, 0) + n
        conn.executemany(
            "INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)"
            " VALUES (?,?,'main',?)", [(did, o, n) for o, n in merged.items()])
        stats["decks"] += 1

    conn.commit()
    stats["unmatched_names"] = unmatched[:20]
    return stats
