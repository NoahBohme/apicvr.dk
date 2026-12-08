"""
Konkurskarantæneregisteret (Erhvervsstyrelsens OAK-indeks).

A daily full copy of the register is kept in its own small SQLite file, next to
(but never inside) the stats DB. The register only holds running quarantines,
so every successful sync replaces the whole table: whatever ERST has removed is
removed here too.

Rules that protect the people in the register:
  * only name, quarantine type and expiry dates are fetched and stored
  * expired records are filtered on every read, not just at the next sync
  * data older than MAX_AGE (48 h) is never served
  * names are never written to a log

Run a sync by hand with: python -m modules.konkurskarantaene
"""
import datetime as dt
import fcntl
import hashlib
import logging
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# distribution.virk.dk only answers on port 80, like the CVR indexes.
_BASE = "http://distribution.virk.dk"
_SEARCH_URL = f"{_BASE}/oak/_search"
_SCROLL_URL = f"{_BASE}/_search/scroll"
_SOURCE = [
    "enhedsNummer",
    "entitetsId",
    "navne",
    "opdateret",
    "konkurskarantaeneOphoer",
    "skaerpetKonkurskarantaeneOphoer",
]
_PAGE_SIZE = 500
_PAGE_PAUSE = 1.0  # seconds between pages; the whole register is ~11 requests
_TIMEOUT = 30

MAX_AGE = dt.timedelta(hours=48)
_SYNC_EVERY = dt.timedelta(hours=23)
_RETRY_AFTER = dt.timedelta(hours=1)
_CHECK_EVERY = 900  # seconds

SOURCE_NAME = "Erhvervsstyrelsens konkurskarantæneregister"
_TZ = ZoneInfo("Europe/Copenhagen")
_KEY_RE = re.compile(r"^(?:\d{1,12}|e-[A-Za-z0-9_-]{1,80})$")


class SyncError(Exception):
    """The register could not be fetched completely; nothing was changed."""


class Unavailable(Exception):
    """There is no copy of the register that is fresh enough to show."""


# --- Configuration (read at call time, so tests and env changes apply) -------

def db_path() -> str:
    explicit = os.getenv("OAK_DB_PATH")
    if explicit:
        return explicit
    # Next to the stats DB, which already lives in the deploy-surviving data dir.
    folder = os.path.dirname(os.getenv("STATS_DB_PATH", "stats.db"))
    return os.path.join(folder, "konkurskarantaene.db")


def indexing_enabled() -> bool:
    """The one switch for search-engine indexing of names and person pages."""
    return os.getenv("KONKURSKARANTAENE_INDEXING", "").strip().lower() in ("1", "true", "yes")


def _suppressed() -> set:
    """Keys hidden on request (objections), comma separated."""
    return {k.strip() for k in os.getenv("KONKURSKARANTAENE_SKJUL", "").split(",") if k.strip()}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def today() -> dt.date:
    return _now().astimezone(_TZ).date()


# --- Storage -----------------------------------------------------------------

@contextmanager
def _db():
    conn = sqlite3.connect(db_path(), timeout=10)
    try:
        # Overwrite deleted rows on disk instead of leaving them in free pages.
        # Deliberately no WAL: it would keep old copies of removed records.
        conn.execute("PRAGMA secure_delete=ON")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS karantaene ("
            " key TEXT PRIMARY KEY, enhedsnummer INTEGER, navn TEXT NOT NULL,"
            " almindelig TEXT, skaerpet TEXT, opdateret TEXT)"
        )
        conn.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
        with conn:
            yield conn
    finally:
        conn.close()


def _set_meta(conn, **values):
    conn.executemany(
        "INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)",
        [(k, None if v is None else str(v)) for k, v in values.items()],
    )


def _get_meta(conn) -> dict:
    return dict(conn.execute("SELECT k, v FROM meta"))


def _parse_time(value):
    return dt.datetime.fromisoformat(value) if value else None


# --- Fetching ----------------------------------------------------------------

def _row(source: dict):
    """One upstream document as a storage row, or None if it is unusable."""
    name = " ".join(str(source.get("navne") or "").split())
    number = source.get("enhedsNummer")
    entity = str(source.get("entitetsId") or "")
    almindelig = (source.get("konkurskarantaeneOphoer") or "")[:10] or None
    skaerpet = (source.get("skaerpetKonkurskarantaeneOphoer") or "")[:10] or None
    if not name or not (almindelig or skaerpet):
        return None
    for value in (almindelig, skaerpet):
        if value:
            dt.date.fromisoformat(value)  # a changed date format must fail the sync
    if number is not None:
        key = str(int(number))
    elif entity:
        # Some records have no enhedsNummer.
        key = "e-" + entity
        if not _KEY_RE.match(key):
            key = "e-" + hashlib.sha256(entity.encode()).hexdigest()[:32]
    else:
        return None
    return (key, None if number is None else int(number), name, almindelig, skaerpet, source.get("opdateret"))


def _call(session, method: str, url: str, body: dict) -> dict:
    token = os.getenv("API_TOKEN", "")
    try:
        response = session.request(
            method, url, json=body, timeout=_TIMEOUT,
            headers={"Authorization": f"Basic {token}"},
        )
    except requests.RequestException as exc:
        raise SyncError(f"transport: {type(exc).__name__}")
    if response.status_code != 200:
        raise SyncError(f"HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError:
        raise SyncError("invalid JSON")


def fetch_all(session=None) -> list:
    """The complete register as storage rows. Raises SyncError if incomplete."""
    session = session or requests.Session()
    scroll_id = None
    seen = 0
    rows = {}
    try:
        data = _call(session, "POST", f"{_SEARCH_URL}?scroll=2m", {
            "size": _PAGE_SIZE, "sort": ["_doc"], "_source": _SOURCE, "query": {"match_all": {}},
        })
        total = None
        while True:
            if data.get("timed_out") or data.get("_shards", {}).get("failed"):
                raise SyncError("partial response")
            scroll_id = data.get("_scroll_id", scroll_id)
            hits = data["hits"]["hits"]
            if total is None:
                total = data["hits"]["total"]
            if not hits:
                break
            for hit in hits:
                seen += 1
                row = _row(hit.get("_source", {}))
                if row:
                    rows[row[0]] = row
            time.sleep(_PAGE_PAUSE)
            data = _call(session, "POST", _SCROLL_URL, {"scroll": "2m", "scroll_id": scroll_id})
    except (KeyError, TypeError, ValueError) as exc:
        raise SyncError(f"unexpected document shape: {type(exc).__name__}")
    finally:
        if scroll_id:
            try:
                _call(session, "DELETE", _SCROLL_URL, {"scroll_id": [scroll_id]})
            except SyncError:
                pass  # it expires by itself after two minutes
    if seen < total:
        raise SyncError(f"got {seen} of {total} documents")
    if len(rows) < seen * 0.95:
        raise SyncError(f"only {len(rows)} of {seen} documents were usable")
    return list(rows.values())


# --- Sync --------------------------------------------------------------------

def _delete_expired(conn):
    day = today().isoformat()
    conn.execute(
        "DELETE FROM karantaene WHERE COALESCE(almindelig, '') < ? AND COALESCE(skaerpet, '') < ?",
        (day, day),
    )


def sync(session=None) -> int:
    """Replace the local copy with the current register. Returns the row count."""
    started = _now()
    with _db() as conn:
        _set_meta(conn, last_attempt=started.isoformat())
        _delete_expired(conn)
        previous = conn.execute("SELECT COUNT(*) FROM karantaene").fetchone()[0]
    try:
        hidden = _suppressed()
        rows = [r for r in fetch_all(session) if r[0] not in hidden]
        # An empty or halved register is far more likely an upstream fault than
        # thousands of quarantines ending the same day.
        if not rows or (previous > 100 and len(rows) < previous / 2):
            raise SyncError(f"suspicious size: {len(rows)} (had {previous})")
    except SyncError as exc:
        with _db() as conn:
            _set_meta(conn, last_error=str(exc))
        raise
    with _db() as conn:
        conn.execute("DELETE FROM karantaene")
        conn.executemany("INSERT INTO karantaene VALUES (?, ?, ?, ?, ?, ?)", rows)
        _delete_expired(conn)
        count = conn.execute("SELECT COUNT(*) FROM karantaene").fetchone()[0]
        _set_meta(conn, last_success=started.isoformat(), last_error=None)
    return count


def sync_if_due() -> bool:
    """Sync when the copy is a day old, backing off after a failed attempt."""
    with _db() as conn:
        meta = _get_meta(conn)
        _delete_expired(conn)
    success = _parse_time(meta.get("last_success"))
    attempt = _parse_time(meta.get("last_attempt"))
    now = _now()
    if success and now - success < _SYNC_EVERY:
        return False
    if attempt and now - attempt < _RETRY_AFTER:
        return False
    with open(db_path() + ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False  # another process is already syncing
        sync()
    return True


def _scheduler():
    while True:
        try:
            sync_if_due()
        except SyncError as exc:
            logger.warning("konkurskarantaene sync failed: %s", exc)
        except Exception as exc:  # keep the thread alive; never log record contents
            logger.warning("konkurskarantaene sync failed: %s", type(exc).__name__)
        time.sleep(_CHECK_EVERY)


_thread = None


def start_scheduler():
    global _thread
    token = os.getenv("API_TOKEN", "")
    if not token or token == "XXXXX" or os.getenv("OAK_SYNC", "1") == "0":
        return
    if _thread is None or not _thread.is_alive():
        _thread = threading.Thread(target=_scheduler, name="oak-sync", daemon=True)
        _thread.start()


# --- Reading -----------------------------------------------------------------

_cache = {"stamp": None, "rows": [], "synced": None}
_cache_lock = threading.Lock()


def _load():
    """Rows and sync time, re-read only when the DB file has changed."""
    path = db_path()
    try:
        stat = os.stat(path)
    except FileNotFoundError:
        return [], None
    stamp = (path, stat.st_mtime_ns, stat.st_size, stat.st_ino)
    with _cache_lock:
        if _cache["stamp"] != stamp:
            with _db() as conn:
                rows = conn.execute(
                    "SELECT key, enhedsnummer, navn, almindelig, skaerpet FROM karantaene"
                ).fetchall()
                synced = _parse_time(_get_meta(conn).get("last_success"))
            rows.sort(key=lambda r: (r[2].casefold(), r[0]))
            _cache.update(stamp=stamp, rows=rows, synced=synced)
        return _cache["rows"], _cache["synced"]


def _record(row, day: str):
    key, number, name, almindelig, skaerpet = row
    almindelig = almindelig if almindelig and almindelig >= day else None
    skaerpet = skaerpet if skaerpet and skaerpet >= day else None
    if not (almindelig or skaerpet):
        return None
    return {
        "id": key,
        "enhedsnummer": number,
        "navn": name,
        "type": "skaerpet" if skaerpet else "almindelig",
        "udloeber": max(d for d in (almindelig, skaerpet) if d),
        "almindelig_udloeber": almindelig,
        "skaerpet_udloeber": skaerpet,
    }


def snapshot():
    """(active records sorted by name, time of last sync). Raises Unavailable."""
    rows, synced = _load()
    if synced is None or _now() - synced > MAX_AGE:
        raise Unavailable()
    day = today().isoformat()
    hidden = _suppressed()
    records = [r for r in (_record(row, day) for row in rows if row[0] not in hidden) if r]
    return records, synced


def get(key: str):
    """(record or None, time of last sync). Raises Unavailable."""
    records, synced = snapshot()
    return next((r for r in records if r["id"] == key), None), synced


def search(records: list, query: str) -> list:
    """Records where every word of the query starts a word in the name."""
    def words_of(text):
        return [w for w in re.split(r"[\s\-]+", text.casefold()) if w]

    terms = words_of(query)
    if not terms:
        return []

    def matches(record):
        words = words_of(record["navn"])
        return all(any(w.startswith(term) for w in words) for term in terms)

    return [r for r in records if matches(r)]


def statistics(records: list) -> dict:
    day = today()
    in_a_year = (day + dt.timedelta(days=365)).isoformat()
    by_year = {}
    for r in records:
        year = r["udloeber"][:4]
        counts = by_year.setdefault(year, {"almindelig": 0, "skaerpet": 0})
        counts[r["type"]] += 1
    skaerpet = sum(r["type"] == "skaerpet" for r in records)
    return {
        "total": len(records),
        "almindelig": len(records) - skaerpet,
        "skaerpet": skaerpet,
        "udloeber_inden_et_aar": sum(r["udloeber"] <= in_a_year for r in records),
        "by_year": sorted((y, c["almindelig"], c["skaerpet"]) for y, c in by_year.items()),
    }


def local_time(value: dt.datetime) -> str:
    return value.astimezone(_TZ).strftime("%d.%m.%Y kl. %H.%M")


def local_iso(value: dt.datetime) -> str:
    return value.astimezone(_TZ).isoformat(timespec="seconds")


if __name__ == "__main__":
    print(f"{sync()} active records stored in {db_path()}")
