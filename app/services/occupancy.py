"""Události a aktuální obsazenost parkovišť (A1).

A2 v endpointu POST /api/v1/lots/{id}/events jen zavolá record_event()
a při DomainError vrátí chybu. Když odpověď obsahuje changed=True,
A2 pošle webhook lot.occupancy_changed.
"""
import json
import sqlite3
from datetime import datetime

from app.services.errors import DomainError
from app.services.timeutils import parse_utc, to_iso, weekday_slot

EVENT_TYPES = {"arrival", "departure", "snapshot"}


def get_lot(conn: sqlite3.Connection, lot_id: str) -> dict:
    row = conn.execute("SELECT * FROM lots WHERE id = ?", (lot_id,)).fetchone()
    if row is None:
        raise DomainError("LOT_NOT_FOUND", f"Parkoviště '{lot_id}' neexistuje.", 404)
    lot = dict(row)
    lot["freeSpots"] = lot["capacity"] - lot["occupied"]
    return lot


def list_lots(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT * FROM lots ORDER BY name").fetchall()
    return [dict(r) | {"freeSpots": r["capacity"] - r["occupied"]} for r in rows]


def record_event(conn: sqlite3.Connection, lot_id: str, event_id: str, event_type: str,
                 timestamp: str, value: int | None = None, source: str | None = None) -> dict:
    """Zpracuje jednu událost. Stejné eventId podruhé vrátí stejnou odpověď a nic nezmění."""
    # 1) Deduplikace
    stored = conn.execute("SELECT response_json FROM events WHERE event_id = ?", (event_id,)).fetchone()
    if stored:
        return json.loads(stored["response_json"])

    # 2) Validace
    if not event_id:
        raise DomainError("INVALID_EVENT", "Chybí eventId.", 422)
    if event_type not in EVENT_TYPES:
        raise DomainError("INVALID_EVENT", f"Neznámý typ události '{event_type}'.", 422,
                          {"allowed": sorted(EVENT_TYPES)})
    try:
        ts = parse_utc(timestamp)
    except (ValueError, AttributeError):
        raise DomainError("INVALID_EVENT", "timestamp musí být ISO 8601 v UTC, např. 2026-12-01T08:14:02Z.", 422)

    lot = get_lot(conn, lot_id)
    capacity, before = lot["capacity"], lot["occupied"]

    # 3) Výpočet nové obsazenosti (nikdy pod 0 ani nad kapacitu)
    if event_type in ("arrival", "departure"):
        count = 1 if value is None else value
        if not isinstance(count, int) or count < 1:
            raise DomainError("INVALID_EVENT", "value musí být kladné celé číslo.", 422)
        after = before + count if event_type == "arrival" else before - count
        if after > capacity:
            raise DomainError("CAPACITY_EXCEEDED", f"Parkoviště '{lot_id}' je plné.", 409,
                              {"occupied": before, "capacity": capacity})
        if after < 0:
            raise DomainError("INVALID_EVENT", f"Odjezd z prázdného parkoviště '{lot_id}'.", 409,
                              {"occupied": before})
    else:  # snapshot = celkový stav ze senzoru
        if not isinstance(value, int) or not 0 <= value <= capacity:
            raise DomainError("INVALID_EVENT", f"Snapshot musí mít value 0–{capacity}.", 422)
        after = value

    response = {
        "eventId": event_id,
        "lotId": lot_id,
        "type": event_type,
        "timestamp": to_iso(ts),
        "occupied": after,
        "capacity": capacity,
        "freeSpots": capacity - after,
        "changed": after != before,
    }

    # 4) Uložení v jedné transakci
    weekday, slot = weekday_slot(ts)
    try:
        with conn:
            conn.execute(
                "INSERT INTO events (event_id, lot_id, type, value, timestamp, weekday, slot, "
                "occupied_after, source, response_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (event_id, lot_id, event_type, value, to_iso(ts), weekday, slot, after, source,
                 json.dumps(response)),
            )
            conn.execute("UPDATE lots SET occupied = ? WHERE id = ?", (after, lot_id))
    except sqlite3.IntegrityError:
        # stejná událost přišla ve stejnou chvíli dvakrát -> vrátíme uloženou odpověď
        stored = conn.execute("SELECT response_json FROM events WHERE event_id = ?", (event_id,)).fetchone()
        if stored:
            return json.loads(stored["response_json"])
        raise
    return response


def insert_history(conn: sqlite3.Connection, lot_id: str, samples: list[tuple[datetime, int]],
                   source: str = "simulator-history") -> None:
    """Rychlé hromadné vložení historie (snapshoty). Používá simulátor a testy."""
    rows = []
    for ts, occupied in samples:
        weekday, slot = weekday_slot(ts)
        iso = to_iso(ts)
        rows.append((f"hist-{lot_id}-{iso}", lot_id, "snapshot", occupied, iso, weekday, slot,
                     occupied, source, "{}"))
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO events (event_id, lot_id, type, value, timestamp, weekday, slot, "
            "occupied_after, source, response_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        if samples:
            last = max(samples, key=lambda s: s[0])[1]
            conn.execute("UPDATE lots SET occupied = ? WHERE id = ?", (last, lot_id))
