"""The card pool: every playable card, filtered, searched and priced.

The Cards page (plans/card-pool.md). One row per CARD at its cheapest playable
price (D1), whether or not the member owns it, found either by its name or by
what it does (D5).

**Held in memory, one copy per process**, keyed on `db.corpus_epoch` like the
name index and for the same reason: the corpus changes once a night and is read
on every keystroke. The SQL this replaced sorted by price in 790ms, because
"cheapest printing" is a subquery per card over 32,652 of them, and a search by
meaning has to score every card's text whatever the database does. It also
needs no migration, which only an ingest runs (see `prices.UNPLAYABLE_SETS`).

No AI (D6). A search here is words against rules text, so it is instant and
free, and it says when it did badly (`weak`) rather than guessing: that flag is
where an inference step would go if one is ever added.
"""
from __future__ import annotations

import math
import re
import sqlite3
import threading
from dataclasses import dataclass, field

from . import db, prices
from .annotate import SEEN, active_version
from .cardtext import cost_sql, text_sql
from .formats import FORMATS
from .mechanics import ARENA_FORMATS
from .names import _NOT_PLAYABLE, _NP_Q, fold
from .role_names import display as role_name
from .roles import ROLES

PAGE = 60
MAX_QUERY = 200
COLOURS = "WUBRG"
_BIT = {c: 1 << i for i, c in enumerate(COLOURS)}
COLOUR_NAMES = {"W": "white", "U": "blue", "B": "black", "R": "red", "G": "green",
                "C": "colorless"}

# What the sentence's noun can be, and the test each one is. `can_command` is
# the corpus's own column: a legendary creature is not the whole of it.
KINDS = ("creature", "instant", "sorcery", "artifact", "enchantment",
         "planeswalker", "land", "battle", "commander")
SORTS = ("match", "played", "price", "price_desc", "name", "mv")

# The price chart's steps: the most a card may cost to fall in each bar. Uneven
# on purpose. Of 544 priced black or green recursion creatures, 262 cost 25
# cents or less and 38 cost over $5 (2026-12-29): even steps would be one bar.
CAPS = (0.25, 0.5, 1, 2, 5, 10, 20, 50)


class Card:
    __slots__ = ("oid", "name", "key", "cost", "mv", "type", "text", "hay", "ci",
                 "rank", "price", "roles", "legal", "banned", "commands", "sets")


@dataclass
class Pool:
    cards: list[Card]
    by_oid: dict[str, Card]
    grams: dict[str, list[int]]         # name trigram -> positions in `cards`
    gram_n: list[int]
    sets: list[dict]


@dataclass(frozen=True)
class Filters:
    colours: str = ""                   # of WUBRGC; empty is any
    kind: str = ""
    role: str = ""
    fmt: str = ""
    max_price: float | None = None
    mv: int | None = None               # at most
    set_code: str = ""
    owned: str = ""                     # "" | "mine" | "not"


def norm(s: str) -> str:
    """Folded, with everything but letters, digits and `+/-` a space, and a
    space at both ends, so " all" cannot match inside "ball"."""
    return " " + " ".join(re.sub(r"[^a-z0-9+/\-]+", " ", fold(s)).split()) + " "


def _grams(key: str) -> set[str]:
    return {key[i:i + 3] for i in range(len(key) - 2)}


# ------------------------------------------------------------- building it

_CACHE: tuple[tuple, Pool] | None = None
_LOCK = threading.Lock()


def pool(conn: sqlite3.Connection) -> Pool:
    """Built once per corpus state. Locked: Starlette runs requests on worker
    threads, and two people opening the page after an ingest would otherwise
    each build it."""
    global _CACHE
    key = db.corpus_epoch(conn)
    hit = _CACHE
    if hit and hit[0] == key:
        return hit[1]
    with _LOCK:
        if _CACHE and _CACHE[0] == key:
            return _CACHE[1]
        p = _build(conn)
        _CACHE = (key, p)
        return p


def _build(conn: sqlite3.Connection) -> Pool:
    legal: dict[str, int] = {}
    banned: dict[str, int] = {}
    bit = {f: 1 << i for i, f in enumerate(FORMATS)}
    for oid, fmt, status in conn.execute(
            "SELECT oracle_id, format, status FROM legality WHERE status != 'not_legal'"):
        if fmt in bit:
            into = banned if status == "banned" else legal
            into[oid] = into.get(oid, 0) | bit[fmt]
    roles: dict[str, set[str]] = {}
    for oid, role in conn.execute(
            "SELECT oracle_id, predicate FROM card_predicate WHERE version=?",
            (active_version(conn),)):
        if role != SEEN and role in ROLES:
            roles.setdefault(oid, set()).add(role)
    seen_roles: dict[frozenset, frozenset] = {}
    sets: dict[str, list] = {}
    in_sets: dict[str, set[str]] = {}
    # Only cards in the pool: "Modern Horizons 3 Tokens" is a set of its own,
    # and picking it would answer with nothing.
    real = {r[0] for r in conn.execute(
        f"SELECT oracle_id FROM card WHERE layout NOT IN ({_NP_Q}) AND retired_at IS NULL",
        _NOT_PLAYABLE)}
    for oid, code, name, day in conn.execute(
            "SELECT oracle_id, set_code, set_name, MIN(released_at) FROM printing"
            " WHERE set_code IS NOT NULL GROUP BY oracle_id, set_code"):
        if oid not in real:
            continue
        in_sets.setdefault(oid, set()).add(code)
        s = sets.setdefault(code, [name or code, day or "", 0])
        s[2] += 1
    cheap = {}
    for m in prices.MARKETS.values():
        cheap[m.key] = prices.cheapest(conn, m)

    cards: list[Card] = []
    for r in conn.execute(
            f"""SELECT c.oracle_id, c.name, {cost_sql('c')}, c.mana_value, c.type_line,
                       {text_sql('c')}, c.color_identity, c.edhrec_rank, c.can_command
                FROM card c WHERE c.layout NOT IN ({_NP_Q}) AND c.retired_at IS NULL""",
            _NOT_PLAYABLE):
        c = Card()
        c.oid, c.name, c.cost, c.mv, c.type, c.text = r[0], r[1], r[2] or "", r[3] or 0, r[4] or "", r[5] or ""
        c.key = norm(c.name)
        c.hay = norm(c.text) + norm(c.type)
        c.ci = sum(b for k, b in _BIT.items() if f'"{k}"' in (r[6] or ""))
        c.rank = r[7] or 10 ** 9
        c.commands = bool(r[8])
        c.price = {k: v.get(c.oid) for k, v in cheap.items()}
        fs = frozenset(roles.get(c.oid, ()))
        c.roles = seen_roles.setdefault(fs, fs)
        c.legal, c.banned = legal.get(c.oid, 0), banned.get(c.oid, 0)
        c.sets = in_sets.get(c.oid, set())
        cards.append(c)
    cards.sort(key=lambda c: (c.rank, c.name))

    grams: dict[str, list[int]] = {}
    gram_n = []
    for i, c in enumerate(cards):
        g = _grams(c.key)
        gram_n.append(len(g))
        for t in g:
            grams.setdefault(t, []).append(i)
    listed = [{"code": k, "name": v[0], "year": v[1][:4], "cards": v[2]}
              for k, v in sorted(sets.items(), key=lambda kv: kv[1][1], reverse=True)]
    return Pool(cards, {c.oid: c for c in cards}, grams, gram_n, listed)


# ------------------------------------------------------------- the filters

def _is_kind(c: Card, kind: str) -> bool:
    return c.commands if kind == "commander" else kind.capitalize() in c.type


def _in_colours(c: Card, colours: str) -> bool:
    """Everything the card's identity needs is among the chosen colours. A
    colourless card needs none, which would put Sol Ring in every search, so
    it is in only when colourless was itself chosen."""
    if not c.ci:
        return "C" in colours
    want = sum(_BIT[k] for k in colours if k in _BIT)
    return c.ci & ~want == 0


def blocked(c: Card, f: Filters, m: prices.Market, own: dict[str, int],
            skip_price: bool = False) -> str | None:
    """Why the filters leave this card out, in the reader's words; None if they
    don't. One function for both, so a card is never hidden for a reason the
    page cannot say. Legality first: it is the reason nobody can fix."""
    if f.fmt:
        b = 1 << list(FORMATS).index(f.fmt)
        if c.banned & b:
            return f"Banned in {FORMATS[f.fmt].name}"
        if not c.legal & b:
            return f"Not legal in {FORMATS[f.fmt].name}"
    if f.colours and not _in_colours(c, f.colours):
        return "Outside those colors" if c.ci else "Colorless"
    if f.kind and not _is_kind(c, f.kind):
        return "A different kind of card"
    if f.role and f.role not in c.roles:
        return f"Not counted as {role_name(f.role)}"
    if f.mv is not None and c.mv > f.mv:
        return "Costs more mana than that"
    if f.set_code and f.set_code not in c.sets:
        return "Not in that set"
    if f.owned == "mine" and not own.get(c.oid):
        return "Not in your collection"
    if f.owned == "not" and own.get(c.oid):
        return "Already in your collection"
    if f.max_price is not None and not skip_price:
        p = c.price[m.key]
        if p is None:
            return "No price on record"
        if p > f.max_price:
            return f"Costs {m.money(p)}"
    return None


# ------------------------------------------------- what the member has

def owned(conn: sqlite3.Connection) -> dict[str, int]:
    return dict(conn.execute(
        "SELECT oracle_id, SUM(quantity) FROM main.collection_item"
        " WHERE oracle_id IS NOT NULL GROUP BY oracle_id"))


def in_decks(conn: sqlite3.Connection, oids: list[str]) -> dict[str, list[dict]]:
    """Which of the member's PAPER decks hold each card (D3). An Arena deck is
    made of wildcards, so a card in one says nothing about the box."""
    if not oids:
        return {}
    out: dict[str, list[dict]] = {}
    for oid, did, name, fmt, n in conn.execute(
            f"""SELECT dc.oracle_id, d.id, d.name, d.format, SUM(dc.quantity)
                FROM main.deck_card dc JOIN main.deck d ON d.id = dc.deck_id
                WHERE dc.oracle_id IN ({','.join('?' * len(oids))}) AND dc.zone != 'maybe'
                GROUP BY dc.oracle_id, d.id ORDER BY d.name""", oids):
        if fmt not in ARENA_FORMATS:
            out.setdefault(oid, []).append({"id": did, "name": name, "quantity": n})
    return out


# ------------------------------------------------------- reading a search

# Words a player uses that no card prints, and what the card prints instead.
# Each alternative is a tuple of fragments that must ALL be in the text; a
# fragment starting `role:` asks for a role tag. Tried in order against the
# query, longest idea first, and the words they match are used up.
#
# The trial that made this list: 11 descriptions typed from memory, 2026-12-29.
# "bounce everything my opponents have" ranked Cyclonic Rift 5,687th on plain
# words, because "bounce" is printed on no card that does it.
_SLANG: list[tuple[str, list[tuple[str, ...]]]] = [
    (r"board ?wipes?|wraths?|sweepers?|(kills?|destroys?) (everything|all creatures)",
     [("role:removal_mass",)]),
    (r"mana ?rocks?", [(" artifact", " add ")]),
    (r"mana ?dorks?", [(" creature", " t add ")]),
    (r"sac(rifice)? outlets?", [("role:sac_outlet",)]),
    (r"token makers?", [("role:token_maker",)]),
    (r"counter ?spells?|counters? (a|target|their) spells?", [(" counter target",)]),
    (r"(comes?|came|coming|put|puts) (in|into|onto) play|etbs?|enters? (the battlefield|play)",
     [(" enters",), (" onto the battlefield",)]),
    (r"(gets?|brings?|puts?|returns?) (\w+ ){0,3}back|recurs?|regrowth|reanimates?",
     [(" return", " graveyard"), (" onto the battlefield", " graveyard")]),
    (r"bounces?|(returns?|sends?|puts?) (it|them|that|everything|a creature|creatures|permanents) (back )?to (their |its owner's |owner's )?hands?", [(" return", " owner s hand"), (" return", " owners hand")]),
    (r"blinks?|flickers?", [(" exile", " return", " battlefield")]),
    (r"tutors?|(search|fetch|look)(es)? (for|my library|your library)|fetch(es)?",
     [(" search your library",)]),
    (r"(steals?|takes?) (control of )?", [(" gain control",)]),
    (r"kills?", [(" destroy",), (" exile target",)]),
    (r"burns?|pings?", [(" damage to any target",), (" damage to",)]),
    (r"drains?", [(" loses", " gain", " life")]),
    (r"pays? (extra|more)|tax(es|ed)?", [(" unless", " pays")]),
    (r"makes?|creates?|making", [(" create",)]),
    (r"for each|for every|per", [(" for each",), (" the number of",)]),
    (r"(for )?free", [(" without paying",)]),
    (r"unblockable", [(" can t be blocked",)]),
    (r"pumps?", [(" gets +",), (" get +",)]),
    (r"doubles?|twice", [(" twice",), (" double",)]),
    (r"clones?|copy|copies", [(" copy",), (" copies",)]),
    (r"extra turns?", [(" extra turn",)]),
    (r"dies|death|dead", [(" dies",), (" die ",)]),
    (r"everything|everyone|everybody|all|every", [(" all ",), (" each ",)]),
    (r"ramps?", [("role:ramp",)]),
    (r"removal", [("role:removal_spot",), ("role:removal_flexible",)]),
    (r"anthems?", [("role:anthem",)]),
    (r"stax", [("role:stax",)]),
    (r"lifegain", [("role:lifegain",)]),
]
_SLANG_RE = [(re.compile(rf"(?<!\S)(?:{p})(?!\S)"), alts) for p, alts in _SLANG]

_STOP = frozenset("""a an and are as at be but by card cards do does for from had has have he her his
    i if in into is it its me my of on one's or our she so some something that the their them then
    there these they thing this those to was we or when whenever where which while who will with would
    you your u can get gets s t cant cannot dont doesnt didnt isnt wont don doesn isn won like where's what whats that's thats""".split())
_NUMBER = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
           "seven": 7, "eight": 8}
_MANA = re.compile(r"(?<!\S)(?:costs? )?(\d+|" + "|".join(_NUMBER) + r")[ -](?:mana|drops?|cmc|cost)(?!\S)")
_COLOUR = re.compile(r"(?<!\S)(white|blue|black|red|green|colou?rless)(?!\S)")


@dataclass
class Query:
    """What a search was read as. `groups` is one entry per idea, each a list
    of alternatives; `mana` and `colours` are hints that raise a card, never
    filters, because "white" may be the card's colour or a word on it."""
    groups: list[list[tuple[str, ...]]] = field(default_factory=list)
    words: list[str] = field(default_factory=list)      # for highlighting
    phrases: list[str] = field(default_factory=list)
    mana: int | None = None
    colours: int = 0
    colourless: bool = False


def _stem(w: str) -> str:
    """Enough to make "draws" find "draw": a prefix, matched at a word start."""
    for end in ("ing", "ed", "es", "s"):
        if w.endswith(end) and len(w) - len(end) >= 3 and not w.endswith("ss"):
            return w[:-1] if end == "es" and not w.endswith(("ches", "shes", "sses", "xes")) else w[:-len(end)]
    return w


def read(q: str) -> Query:
    s = norm(q[:MAX_QUERY])
    out = Query()
    m = _MANA.search(s)
    if m:
        out.mana = int(m[1]) if m[1].isdigit() else _NUMBER[m[1]]
        s = s[:m.start()] + " " + s[m.end():]
    for m in _COLOUR.finditer(s):
        k = next((k for k, n in COLOUR_NAMES.items() if n == m[1].replace("colour", "color")), None)
        if k == "C":
            out.colourless = True
        else:
            out.colours |= _BIT[k]
    if out.colours or out.colourless:
        s = _COLOUR.sub(" ", s)
    plain = [w for w in s.split() if w not in _STOP or w.isdigit()]
    out.phrases = [f" {_stem(a)}" + r"\w* (?:\w+ ){0,2}" + _stem(b)
                   for a, b in zip(plain, plain[1:]) if a.isalpha() and b.isalpha()]
    for rx, alts in _SLANG_RE:
        if rx.search(s):
            s = rx.sub("  ", s)
            out.groups.append(alts)
            out.words += [f.strip() for a in alts for f in a if not f.startswith("role:")]
    for w in s.split():
        if w in _STOP:
            continue
        w = _stem(w)
        if any(g == [(f" {w}",)] for g in out.groups):
            continue
        out.groups.append([(f" {w}",)])
        out.words.append(w)
    return out


def _hit(c: Card, alts: list[tuple[str, ...]]) -> bool:
    for a in alts:
        for frag in a:
            if frag.startswith("role:"):
                if frag[5:] not in c.roles:
                    break
            elif frag not in c.hay:
                break
        else:
            return True
    return False


# How much of what was asked a card must match to be listed at all, against
# the best card found; and the share of it under which the page says it did
# badly instead of presenting guesses as answers.
KEEP = 0.7
WEAK = 0.7
# What being widely played is worth, against 1.0 for matching every idea. At
# 0.15 the 11-description trial left Cyclonic Rift 129th of 267 cards that all
# matched "bounce everything my opponents have" in full.
PLAYED = 0.4
# A word on no card at all. Weighed like an uncommon one: at 2.0, "zzqx
# blorptang vv" was a confident match for Vv'viza on its last two letters.
UNKNOWN = 5.0


def by_meaning(p: Pool, q: Query) -> list[tuple[float, float, Card]]:
    """Cards whose text answers `q`: (score, share of the ideas matched, card),
    best first.

    Ideas are weighted by rarity, so "treasure" outweighs "opponent". Then,
    among cards that match as much, the ones that say it in one sentence, in
    the asker's order, at the cost and colour they remembered, and that people
    play: a half-remembered card is nearly always a card someone played.
    """
    if not q.groups:
        return []
    n = len(p.cards)
    hits = [[_hit(c, g) for c in p.cards] for g in q.groups]
    weight = [math.log((n + 1) / (sum(h) + 1)) + 0.2 if any(h) else UNKNOWN for h in hits]
    whole = sum(weight)
    share = [sum(w for w, h in zip(weight, hits) if h[i]) / whole for i in range(n)]
    best = max(share)
    if best <= 0:
        return []
    out = []
    phrases = [re.compile(x) for x in q.phrases]
    for i, c in enumerate(p.cards):
        if share[i] < best * KEEP:
            continue
        s = share[i]
        if len(q.groups) > 1:
            lines = [norm(x) for x in re.split(r"\n|(?<=\.) ", c.text)]
            s += 0.25 * max((sum(w for w, g in zip(weight, q.groups)
                                 if any(all(f in ln or f.startswith("role:") for f in a) for a in g))
                             for ln in lines), default=0) / whole
        if phrases:
            s += 0.2 * sum(bool(x.search(c.hay)) for x in phrases) / len(phrases)
        if q.mana is not None:
            s += 0.2 if c.mv == q.mana else -0.1
        if q.colours or q.colourless:
            s += 0.2 if (c.ci == q.colours if not q.colourless else not c.ci) else -0.1
        if not (c.legal or c.banned):
            # Playtest and joke cards copy a real card's text ("White Rhystic
            # Study"), so they match as well as the card meant.
            s -= 0.3
        s += PLAYED * max(0.0, 1 - math.log1p(min(c.rank, 40000)) / math.log1p(40000))
        out.append((s, share[i], c))
    out.sort(key=lambda t: (-t[0], t[2].rank, t[2].name))
    return out


NAMES_SHOWN = 6
FUZZY = 0.5


def by_name(p: Pool, q: str) -> tuple[list[Card], bool]:
    """Cards the query names, and whether it took a spelling guess.

    Exact, then starts with it, then holds every word of it. Only when none
    does is a misspelling assumed, by shared three-letter runs: "ristic study"
    shares enough with Rhystic Study to be sure, and a described card shares
    nothing with any name.
    """
    key = norm(q)
    words = key.split()
    if len(key) < 4:
        return [], False
    found = []
    for c in p.cards:
        if key in c.key or all(f" {w}" in c.key for w in words):
            faces = [norm(x) for x in c.name.split(" // ")]
            order = 0 if key == c.key or key in faces else 1 if c.key.startswith(key.rstrip()) else 2
            found.append((order, c))
    if found:
        found.sort(key=lambda t: t[0])          # stable: `cards` is by play
        return [c for _, c in found], False
    g = _grams(key)
    shared: dict[int, int] = {}
    for t in g:
        for i in p.grams.get(t, ()):
            shared[i] = shared.get(i, 0) + 1
    near = sorted(((2 * k / (len(g) + p.gram_n[i]), -i) for i, k in shared.items()), reverse=True)
    near = [(s, -i) for s, i in near[:NAMES_SHOWN] if s >= FUZZY]
    if not near:
        return [], False
    return [p.cards[i] for s, i in near if s >= near[0][0] - 0.12], True


# ------------------------------------------------------------- one page

LEAD = 60
_REMINDER = re.compile(r"\s*\([^)]*\)")


def _marks(line: str, words: list[str]) -> list[dict]:
    """`line` cut into runs, the matched ones marked. Typed runs rather than
    markup, for the reason `Prose.svelte` gives: rules text is data."""
    keys = sorted({re.escape(w) for w in words if len(w) > 2}, key=len, reverse=True)
    if not keys:
        return [{"t": line}]
    rx = re.compile(r"(?<![a-z])(?:" + "|".join(keys) + r")[a-z]*", re.I)
    out, at = [], 0
    for m in rx.finditer(line):
        if m.start() > at:
            out.append({"t": line[at:m.start()]})
        out.append({"t": m[0], "hit": True})
        at = m.end()
    if at < len(line):
        out.append({"t": line[at:]})
    return out


def _says(c: Card, q: Query | None) -> list[dict]:
    """The rules text a row shows: the part that answers the search, or all of
    it without reminder text. A forgotten card is recognised by this line."""
    text = _REMINDER.sub("", c.text)
    lines = [x.strip() for x in text.split("\n") if x.strip() and x.strip() != "//"]
    if not lines:
        return []
    if not q or not q.words:
        # "Reach" is a line of its own on the card; run together it read as
        # "Reach Whenever Six attacks".
        return [{"t": " ".join(x if x[-1] in '.!?")' else x + "." for x in lines)}]
    best = max(lines, key=lambda x: sum(f" {w}" in norm(x) for w in q.words))
    out = _marks(best, q.words)
    # A row is one line, cut at the end. If the match is past the cut, start
    # the line just before it.
    if len(out) > 1 and not out[0].get("hit") and len(out[0]["t"]) > LEAD:
        head = out[0]["t"]
        out[0] = {"t": "…" + head[head.rfind(" ", 0, len(head) - LEAD // 2):]}
    return out


def _row(c: Card, m: prices.Market, own: dict, decks: dict, art: dict,
         q: Query | None = None, why: str | None = None) -> dict:
    return {"image": (art.get(c.oid) or {}).get("image_normal"),
            "oracle_id": c.oid, "name": c.name, "mana_cost": c.cost, "type_line": c.type,
            "says": _says(c, q), "price": c.price[m.key], "own": own.get(c.oid, 0),
            "decks": decks.get(c.oid, []), "blocked": why}


def find(conn: sqlite3.Connection, q: str = "", f: Filters = Filters(),
         sort: str = "", offset: int = 0) -> dict:
    """One page of the pool, plus what a search named and what it missed.

    `names` are cards the query names, shown whatever the filters say, with the
    reason in `blocked`: someone who types "dockside" wants Dockside. `hidden`
    is the same courtesy for a description, when the best answer to it is a
    card the filters leave out (P4).
    """
    p = pool(conn)
    m = prices.market(conn)
    own = owned(conn)
    q = " ".join((q or "").split())[:MAX_QUERY]
    named: list[Card] = []
    guessed = weak = False
    hidden = None
    query = None
    if q:
        query = read(q)
        named, guessed = by_name(p, q)
        found = by_meaning(p, query)
        weak = not named and (not found or found[0][1] < WEAK)
        shown = {c.oid for c in named[:NAMES_SHOWN]}
        found = [t for t in found if t[2].oid not in shown]
        # A misspelt NAME is not a description: "ristic study" also "means"
        # every card that says "study", and listing them buries the answer.
        if guessed and found and found[0][1] < 1:
            found = []
        base = [c for _, _, c in found]
        if found and not named:
            # The best answer, or a BANNED card near the top: a ban costs a
            # card its play count, which is what would have put it first.
            # Dockside Extortionist is 5th for its own description.
            for n, (_, _, c) in enumerate(found[:10]):
                why = blocked(c, f, m, own)
                if why and (n == 0 or why.startswith("Banned")):
                    hidden = (c, why)
                    break
    else:
        base = p.cards
    unpriced_ok = [c for c in base if blocked(c, f, m, own, skip_price=True) is None]
    bars = [0] * (len(CAPS) + 1)
    unpriced = 0
    for c in unpriced_ok:
        v = c.price[m.key]
        if v is None:
            unpriced += 1
        else:
            bars[next((i for i, cap in enumerate(CAPS) if v <= cap), len(CAPS))] += 1
    if f.max_price is None:
        cards = unpriced_ok
    else:
        cards = [c for c in unpriced_ok
                 if c.price[m.key] is not None and c.price[m.key] <= f.max_price]
    sort = sort if sort in SORTS else ""
    if not sort or (sort == "match" and not q):
        sort = "match" if q else "played"
    if sort == "played":
        cards = sorted(cards, key=lambda c: (c.rank, c.name))
    elif sort in ("price", "price_desc"):
        sign = 1 if sort == "price" else -1
        cards = sorted(cards, key=lambda c: (c.price[m.key] is None,
                                             sign * (c.price[m.key] or 0), c.name))
    elif sort == "name":
        cards = sorted(cards, key=lambda c: c.key)
    elif sort == "mv":
        cards = sorted(cards, key=lambda c: (c.mv, c.rank, c.name))
    offset = max(0, offset)
    page = cards[offset:offset + PAGE]
    named_total = len(named)
    named = named[:NAMES_SHOWN] if offset == 0 else []
    oids = [c.oid for c in [*page, *named, *([hidden[0]] if hidden else [])]]
    decks = in_decks(conn, oids)
    from .edit import printings as shown_printings
    art = shown_printings(conn, oids)       # yours if you own one, as everywhere
    return {"q": q, "total": len(cards), "owned": sum(1 for c in cards if own.get(c.oid)),
            "limit": PAGE, "offset": offset, "sort": sort,
            "names": [_row(c, m, own, decks, art, None, blocked(c, f, m, own)) for c in named],
            "names_total": named_total, "guessed": guessed, "weak": weak,
            "hidden": _row(hidden[0], m, own, decks, art, query, hidden[1])
            if hidden and offset == 0 else None,
            "cards": [_row(c, m, own, decks, art, query) for c in page],
            "prices": {"caps": list(CAPS), "counts": bars, "unpriced": unpriced},
            "collection": sum(own.values())}


def detail(conn: sqlite3.Connection, oid: str) -> dict:
    """What the viewer adds to a card's text: what you have of it, where it is
    legal, and every printing with its price, cheapest playable first."""
    have: dict[str, int] = {}
    loose = 0
    for sid, n in conn.execute(
            "SELECT scryfall_id, SUM(quantity) FROM main.collection_item"
            " WHERE oracle_id=? GROUP BY scryfall_id", (oid,)):
        have[sid] = n
        loose += n
    status = dict(conn.execute("SELECT format, status FROM legality WHERE oracle_id=?", (oid,)))
    return {"own": loose, "decks": in_decks(conn, [oid]).get(oid, []),
            # Every deck, Arena's too: what "Add to a deck" checks first.
            "held_by": [r[0] for r in conn.execute(
                "SELECT DISTINCT deck_id FROM main.deck_card WHERE oracle_id=?"
                " AND zone != 'maybe'", (oid,))],
            "legal": [{"name": f.name, "status": status.get(k, "not_legal")}
                      for k, f in FORMATS.items()],
            "printings": [r | {"own": have.get(r["scryfall_id"], 0)}
                          for r in prices.printings(conn, oid)]}
