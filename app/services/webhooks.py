"""Webhooky (A2): registrace odběratelů, podpis HMAC a doručování s opakováním.

Jak to funguje:
  * Při změně obsazenosti se pro každého aktivního odběratele uloží do tabulky `deliveries`
    řádek se stavem 'pending'. Samotné odeslání dělá vlákno na pozadí, takže API neblokuje.
  * Selže-li doručení, zkusí se znovu po 1 s, 10 s, 1 min a 5 min (WEBHOOK_RETRY_DELAYS).
    Když selže i poslední pokus, doručení dostane stav 'failed' a odběratel 'inactive'.
  * Nedoručené zprávy jsou v databázi, takže po restartu API se doručování obnoví.
"""
import hashlib
import hmac
import heapq
import json
import logging
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.parse import urlparse

import httpx

from app.data.db import get_conn
from app.services.errors import DomainError
from app.services.timeutils import parse_utc, to_iso, utcnow

log = logging.getLogger("parkdata.webhooks")

EVENT_OCCUPANCY_CHANGED = "lot.occupancy_changed"
EVENT_PING = "ping"

SCHEMA = """
CREATE TABLE IF NOT EXISTS webhooks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,       -- veřejně jako 'sub-<id>'
    url         TEXT NOT NULL UNIQUE,
    status      TEXT NOT NULL CHECK (status IN ('pending', 'active', 'inactive')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deliveries (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    webhook_id       INTEGER NOT NULL REFERENCES webhooks(id) ON DELETE CASCADE,
    event_id         TEXT NOT NULL,                       -- hlavička X-Event-Id
    event            TEXT NOT NULL,
    payload          TEXT NOT NULL,                       -- přesné tělo, které se odesílá (a podepisuje)
    status           TEXT NOT NULL CHECK (status IN ('pending', 'delivered', 'failed')),
    attempts         INTEGER NOT NULL DEFAULT 0,
    last_status_code INTEGER,
    last_error       TEXT,
    created_at       TEXT NOT NULL,
    last_attempt_at  TEXT,
    next_attempt_at  TEXT,
    UNIQUE (webhook_id, event_id)
);
CREATE INDEX IF NOT EXISTS idx_deliveries_webhook ON deliveries (webhook_id, id);
"""


def init_webhook_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def sign(secret: str, body: bytes) -> str:
    """Hodnota hlavičky X-Signature: sha256=<HMAC-SHA256(secret, tělo)>."""
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def encode_body(payload: dict) -> str:
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def public_id(webhook_id: int) -> str:
    return f"sub-{webhook_id}"


def _webhook_not_found(sub_id: str) -> DomainError:
    return DomainError("WEBHOOK_NOT_FOUND", f"Odběratel '{sub_id}' neexistuje.", 404)


def _parse_public_id(sub_id: str) -> int:
    prefix, _, number = sub_id.partition("-")
    if prefix != "sub" or not number.isdigit():
        raise _webhook_not_found(sub_id)
    return int(number)


def _serialize_webhook(row: sqlite3.Row) -> dict:
    return {"id": public_id(row["id"]), "url": row["url"], "status": row["status"], "createdAt": row["created_at"]}


def _serialize_delivery(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "eventId": row["event_id"],
        "event": row["event"],
        "status": row["status"],
        "attempts": row["attempts"],
        "lastStatusCode": row["last_status_code"],
        "lastError": row["last_error"],
        "createdAt": row["created_at"],
        "lastAttemptAt": row["last_attempt_at"],
        "nextAttemptAt": row["next_attempt_at"],
    }


def validate_url(url: str) -> str:
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or len(url) > 2048:
        raise DomainError("INVALID_URL", "url musí být platná adresa http:// nebo https://.", 422, {"url": url[:200]})
    return url


# ---- čtení a mazání odběratelů -------------------------------------------------------------

def list_webhooks(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT * FROM webhooks WHERE status != 'pending' ORDER BY id").fetchall()
    return [_serialize_webhook(r) for r in rows]


def delete_webhook(conn: sqlite3.Connection, sub_id: str) -> None:
    with conn:
        deleted = conn.execute("DELETE FROM webhooks WHERE id = ? AND status != 'pending'",
                               (_parse_public_id(sub_id),)).rowcount
    if not deleted:
        raise _webhook_not_found(sub_id)


def list_deliveries(conn: sqlite3.Connection, sub_id: str, page: int, page_size: int) -> dict:
    webhook_id = _parse_public_id(sub_id)
    if conn.execute("SELECT 1 FROM webhooks WHERE id = ? AND status != 'pending'", (webhook_id,)).fetchone() is None:
        raise _webhook_not_found(sub_id)
    total = conn.execute("SELECT COUNT(*) FROM deliveries WHERE webhook_id = ?", (webhook_id,)).fetchone()[0]
    rows = conn.execute("SELECT * FROM deliveries WHERE webhook_id = ? ORDER BY id DESC LIMIT ? OFFSET ?",
                        (webhook_id, page_size, (page - 1) * page_size)).fetchall()
    return {
        "items": [_serialize_delivery(r) for r in rows],
        "page": page,
        "pageSize": page_size,
        "total": total,
        "totalPages": -(-total // page_size),
    }


# ---- registrace a doručování -------------------------------------------------------------

class WebhookManager:
    def __init__(self, db_path: str, secret: str, retry_delays: tuple[float, ...] = (1, 10, 60, 300),
                 timeout: float = 3.0, workers: int = 4):
        self.db_path = db_path
        self.secret = secret
        self.retry_delays = tuple(retry_delays)
        self.timeout = timeout
        self._workers = workers
        self._http = httpx.Client(timeout=timeout, follow_redirects=False)
        self._cond = threading.Condition()
        self._heap: list[tuple[float, int]] = []      # (kdy, id doručení)
        self._stopping = False
        self._thread: threading.Thread | None = None
        self._pool: ThreadPoolExecutor | None = None

    # -- životní cyklus --

    def start(self) -> None:
        """Spustí vlákno na pozadí a naplánuje doručení, která zůstala nedoručená z minulého běhu."""
        self._stopping = False
        self._pool = ThreadPoolExecutor(max_workers=self._workers, thread_name_prefix="webhook")
        conn = get_conn(self.db_path)
        try:
            rows = conn.execute("SELECT id, next_attempt_at FROM deliveries WHERE status = 'pending'").fetchall()
        finally:
            conn.close()
        now = utcnow()
        for row in rows:
            due = parse_utc(row["next_attempt_at"]) if row["next_attempt_at"] else now
            self._schedule(row["id"], max((due - now).total_seconds(), 0.0))
        self._thread = threading.Thread(target=self._run, name="webhook-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._cond:
            self._stopping = True
            self._cond.notify_all()
        if self._thread:
            self._thread.join(timeout=5)
        if self._pool:
            self._pool.shutdown(wait=True, cancel_futures=True)
        self._http.close()

    # -- registrace --

    def register(self, url: str) -> tuple[dict, bool]:
        """Zaregistruje odběratele a ověří adresu podepsaným pingem.

        Vrátí (odběratel, vytvořen_nově). Stejná adresa podruhé = stejný odběratel, znovu se
        aktivuje (B se při startu registruje pokaždé, nechceme duplicity).
        """
        url = validate_url(url)
        conn = get_conn(self.db_path)
        try:
            created = False
            row = conn.execute("SELECT * FROM webhooks WHERE url = ?", (url,)).fetchone()
            if row is None:
                now = to_iso(utcnow())
                try:
                    with conn:
                        conn.execute("INSERT INTO webhooks (url, status, created_at, updated_at) "
                                     "VALUES (?, 'pending', ?, ?)", (url, now, now))
                    created = True
                except sqlite3.IntegrityError:        # souběžná registrace stejné adresy
                    pass
                row = conn.execute("SELECT * FROM webhooks WHERE url = ?", (url,)).fetchone()

            ping = {"event": EVENT_PING, "subscriptionId": public_id(row["id"]), "timestamp": to_iso(utcnow())}
            status_code, error = self._post(url, encode_body(ping), f"ping-{uuid.uuid4()}")
            if not (status_code and 200 <= status_code < 300):
                if created:
                    with conn:
                        conn.execute("DELETE FROM webhooks WHERE id = ?", (row["id"],))
                log.warning("Registrace %s odmítnuta, ping selhal (status=%s, chyba=%s)", url, status_code, error)
                raise DomainError("WEBHOOK_UNREACHABLE",
                                  f"Adresa {url} neodpověděla 2xx na testovací ping, odběratel nebyl zaregistrován.",
                                  422, {"url": url, "statusCode": status_code, "reason": error})

            with conn:
                conn.execute("UPDATE webhooks SET status = 'active', updated_at = ? WHERE id = ?",
                             (to_iso(utcnow()), row["id"]))
            row = conn.execute("SELECT * FROM webhooks WHERE id = ?", (row["id"],)).fetchone()
            log.info("Odběratel %s (%s) aktivní, nově=%s", public_id(row["id"]), url, created)
            return _serialize_webhook(row), created
        finally:
            conn.close()

    # -- odeslání změny --

    def notify_occupancy_changed(self, result: dict) -> None:
        """Uloží doručení pro všechny aktivní odběratele a předá je vláknu na pozadí. Nečeká na síť."""
        try:
            payload = {
                "event": EVENT_OCCUPANCY_CHANGED,
                "lotId": result["lotId"],
                "occupied": result["occupied"],
                "capacity": result["capacity"],
                "freeSpots": result["freeSpots"],
                "timestamp": result["timestamp"],
            }
            body, event_id, now = encode_body(payload), f"parkdata-{result['eventId']}", to_iso(utcnow())
            conn = get_conn(self.db_path)
            try:
                with conn:
                    ids = []
                    for hook in conn.execute("SELECT id FROM webhooks WHERE status = 'active'").fetchall():
                        cur = conn.execute(
                            "INSERT OR IGNORE INTO deliveries (webhook_id, event_id, event, payload, status, "
                            "created_at, next_attempt_at) VALUES (?, ?, ?, ?, 'pending', ?, ?)",
                            (hook["id"], event_id, EVENT_OCCUPANCY_CHANGED, body, now, now))
                        if cur.rowcount:
                            ids.append(cur.lastrowid)
            finally:
                conn.close()
            for delivery_id in ids:
                self._schedule(delivery_id, 0.0)
        except Exception:  # událost už je uložená, kvůli webhooku nesmí spadnout odpověď API
            log.exception("Webhook pro událost %s se nepodařilo naplánovat", result.get("eventId"))

    # -- vnitřek: plánovač a pokusy o doručení --

    def _post(self, url: str, body: str, event_id: str) -> tuple[int | None, str | None]:
        headers = {"Content-Type": "application/json", "X-Signature": sign(self.secret, body.encode()),
                   "X-Event-Id": event_id}
        try:
            response = self._http.post(url, content=body.encode(), headers=headers)
            return response.status_code, None
        except httpx.HTTPError as exc:
            return None, f"{type(exc).__name__}: {exc}"[:300]

    def _schedule(self, delivery_id: int, delay: float) -> None:
        with self._cond:
            heapq.heappush(self._heap, (time.monotonic() + delay, delivery_id))
            self._cond.notify_all()

    def _run(self) -> None:
        while True:
            with self._cond:
                while not self._stopping:
                    if not self._heap:
                        self._cond.wait()
                        continue
                    wait = self._heap[0][0] - time.monotonic()
                    if wait <= 0:
                        break
                    self._cond.wait(wait)
                if self._stopping:
                    return
                _, delivery_id = heapq.heappop(self._heap)
            try:
                self._pool.submit(self._attempt, delivery_id)
            except RuntimeError:        # pool už je zavřený
                return

    def _attempt(self, delivery_id: int) -> None:
        try:
            self._attempt_inner(delivery_id)
        except Exception:
            log.exception("Chyba při doručování webhooku #%s", delivery_id)

    def _attempt_inner(self, delivery_id: int) -> None:
        conn = get_conn(self.db_path)
        try:
            d = conn.execute(
                "SELECT d.*, w.url, w.status AS webhook_status FROM deliveries d "
                "JOIN webhooks w ON w.id = d.webhook_id WHERE d.id = ?", (delivery_id,)).fetchone()
            if d is None or d["status"] != "pending":
                return
            if d["webhook_status"] != "active":
                with conn:
                    conn.execute("UPDATE deliveries SET status = 'failed', last_error = ?, next_attempt_at = NULL "
                                 "WHERE id = ?", ("Odběratel není aktivní.", delivery_id))
                return

            status_code, error = self._post(d["url"], d["payload"], d["event_id"])
            attempts, now = d["attempts"] + 1, to_iso(utcnow())
            sub = public_id(d["webhook_id"])

            if status_code and 200 <= status_code < 300:
                with conn:
                    conn.execute("UPDATE deliveries SET status = 'delivered', attempts = ?, last_status_code = ?, "
                                 "last_error = NULL, last_attempt_at = ?, next_attempt_at = NULL WHERE id = ?",
                                 (attempts, status_code, now, delivery_id))
                log.info("Webhook %s -> %s doručen (pokus %d, status %s)", d["event_id"], sub, attempts, status_code)
                return

            reason = error or f"Odpověď {status_code}"
            if attempts - 1 < len(self.retry_delays):
                delay = self.retry_delays[attempts - 1]
                next_at = to_iso(utcnow() + timedelta(seconds=delay))
                with conn:
                    conn.execute("UPDATE deliveries SET attempts = ?, last_status_code = ?, last_error = ?, "
                                 "last_attempt_at = ?, next_attempt_at = ? WHERE id = ?",
                                 (attempts, status_code, reason, now, next_at, delivery_id))
                log.warning("Webhook %s -> %s selhal (pokus %d: %s), další pokus za %gs",
                            d["event_id"], sub, attempts, reason, delay)
                self._schedule(delivery_id, delay)
            else:
                with conn:
                    conn.execute("UPDATE deliveries SET status = 'failed', attempts = ?, last_status_code = ?, "
                                 "last_error = ?, last_attempt_at = ?, next_attempt_at = NULL WHERE id = ?",
                                 (attempts, status_code, reason, now, delivery_id))
                    conn.execute("UPDATE webhooks SET status = 'inactive', updated_at = ? "
                                 "WHERE id = ? AND status = 'active'", (now, d["webhook_id"]))
                log.error("Webhook %s -> %s definitivně selhal po %d pokusech (%s), odběratel je inactive",
                          d["event_id"], sub, attempts, reason)
        finally:
            conn.close()
