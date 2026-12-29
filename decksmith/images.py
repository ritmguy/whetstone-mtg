"""Card pictures by a second road, for when Scryfall's nearest server is down.

The browser loads pictures straight from Scryfall, and that stays the normal
path. But `cards.scryfall.io` answers each region with a different server, and
on 2026-12-29 the one this network is given (40.160.72.110) refused every
connection, from five other countries too, while the servers Berlin and Tokyo
are given returned the same picture. A browser cannot choose its server. This
can: it asks DNS what OTHER regions are told, and tries those.

**Only ever a card picture from Scryfall.** The caller names a printing, never
an address; the path is built here; redirects are not followed; and TLS still
checks the certificate for `cards.scryfall.io` whatever address was dialled,
so a wrong DNS answer fails instead of serving someone else's bytes.

Found addresses are not written down in the code: they are Scryfall's to move.
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from . import db

HOST = "cards.scryfall.io"
SIZES = ("small", "normal", "large", "art_crop")
FACES = ("front", "back")
_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")

# Networks to ask DNS on behalf of: universities in Berlin, Tokyo, Sydney and
# Cape Town, chosen only for being far apart. They are sent as the EDNS "client
# subnet"; nothing is ever sent to them, and nothing about a member is sent.
_REGIONS = ("130.149.0.0/24", "133.11.0.0/24", "129.78.0.0/24", "137.158.0.0/24")
_DNS = "https://dns.google/resolve"

TIMEOUT = 4                     # a server that is down refuses in ~15ms
ADDRESSES_FOR = 3600            # seconds an answer from DNS is used
REST = 300                      # seconds a failed server is left alone
MAX_BYTES = 3 << 20
CACHE_BYTES = 1 << 30           # ~10,000 scans at ~100KB
_SWEEP_EVERY = 200              # files written between checks of that cap

_AGENT = "deck-image-relay/1.0"
_lock = threading.Lock()
_found: tuple[float, list[str]] = (0.0, [])
_resting: dict[str, float] = {}
_good: str | None = None
_written = 0
# A page asks for up to 60 at once, and each holds a worker thread the rest of
# the app shares.
_slots = threading.BoundedSemaphore(8)


class Unavailable(Exception):
    """No Scryfall server gave the picture."""


def cache_dir() -> Path:
    """`data/images`: beside the databases, on the same mount, not in a backup."""
    return Path(os.environ.get("DECKSMITH_IMAGES", db.DB_DIR.parent / "images"))


# ------------------------------------------------------------- the servers

def _local() -> list[str]:
    try:
        return [a[4][0] for a in socket.getaddrinfo(HOST, 443, socket.AF_INET,
                                                    socket.SOCK_STREAM)]
    except OSError:
        return []


def _ask(region: str) -> list[str]:
    q = urllib.parse.urlencode({"name": HOST, "type": "A", "edns_client_subnet": region})
    try:
        req = urllib.request.Request(f"{_DNS}?{q}", headers={"User-Agent": _AGENT})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            got = json.loads(r.read(65536))
        return [a["data"] for a in got.get("Answer", []) if a.get("type") == 1]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def _public(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_global
    except ValueError:
        return False


def _elsewhere() -> list[str]:
    """What other regions are told, asked at most once an hour."""
    global _found
    with _lock:
        at, ips = _found
        if ips and time.monotonic() - at < ADDRESSES_FOR:
            return ips
        ips = list(dict.fromkeys(ip for r in _REGIONS for ip in _ask(r) if _public(ip)))
        if ips:
            _found = (time.monotonic(), ips)
        return ips


def _servers():
    """Addresses worth trying, the last one that worked first. A generator, so
    the other regions are only looked up when nearer servers have failed."""
    now, tried = time.monotonic(), set()

    def fresh(ips):
        for ip in ips:
            if ip not in tried and _resting.get(ip, 0) <= now:
                tried.add(ip)
                yield ip
    if _good:
        yield from fresh([_good])
    yield from fresh(ip for ip in _local() if _public(ip))
    yield from fresh(_elsewhere())


# ------------------------------------------------------------- one picture

class _Dial(http.client.HTTPSConnection):
    """HTTPS to `HOST` at a chosen address. SNI and the certificate check use
    the NAME, so only the real Scryfall can answer."""

    def __init__(self, ip: str):
        super().__init__(HOST, timeout=TIMEOUT, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, 443), TIMEOUT)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=HOST)
        except Exception:
            sock.close()
            raise


def _get(ip: str, path: str) -> bytes | None:
    """The JPEG at `path`, None if Scryfall says there is none. Anything else
    raises, and the next server is tried."""
    c = _Dial(ip)
    try:
        c.request("GET", path, headers={"User-Agent": _AGENT, "Accept": "image/jpeg"})
        r = c.getresponse()
        if r.status == 404:
            return None
        body = r.read(MAX_BYTES + 1) if r.status == 200 else b""
        if not body.startswith(b"\xff\xd8") or len(body) > MAX_BYTES:
            raise OSError(f"{r.status}, not a picture")
        return body
    finally:
        c.close()


def picture(size: str, face: str, scryfall_id: str) -> bytes | None:
    """The picture, from the saved copy or the first server that has it. None
    if there is no such picture; `Unavailable` if nobody answered."""
    global _good
    if size not in SIZES or face not in FACES or not _ID.fullmatch(scryfall_id):
        return None
    saved = cache_dir() / size / face / f"{scryfall_id}.jpg"
    try:
        body = saved.read_bytes()
        os.utime(saved)                 # the sweep drops the longest unread
        return body
    except OSError:
        pass
    path = f"/{size}/{face}/{scryfall_id[0]}/{scryfall_id[1]}/{scryfall_id}.jpg"
    with _slots:
        for ip in _servers():
            try:
                body = _get(ip, path)
            except (OSError, http.client.HTTPException):
                _resting[ip] = time.monotonic() + REST
                if _good == ip:
                    _good = None
                continue
            _good = ip
            if body is not None:
                _save(saved, body)
            return body
    raise Unavailable(HOST)


def _save(to: Path, body: bytes) -> None:
    """Written beside and renamed, so a reader never sees half a picture. A
    full or read-only disk costs the copy, not the picture."""
    global _written
    try:
        to.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=to.parent, suffix=".part")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(body)
            os.replace(tmp, to)
        except OSError:
            Path(tmp).unlink(missing_ok=True)
            raise
    except OSError:
        return
    with _lock:
        due = _written % _SWEEP_EVERY == 0
        _written += 1
    if due:
        sweep()


def sweep(cap: int | None = None) -> int:
    """Delete the longest-unread pictures until the rest fit in nine tenths of
    `cap`. Only `*.jpg` under this module's own size/face folders."""
    cap = CACHE_BYTES if cap is None else cap
    files = []
    for size in SIZES:
        for f in (cache_dir() / size).glob("*/*.jpg"):
            try:
                st = f.stat()
                files.append((st.st_mtime, st.st_size, f))
            except OSError:
                pass
    total, gone = sum(f[1] for f in files), 0
    if total <= cap:
        return 0
    for _, n, f in sorted(files, key=lambda x: x[0]):
        if total <= cap * 0.9:
            break
        f.unlink(missing_ok=True)
        total -= n
        gone += 1
    return gone
