"""Příjem události (A2): zavolá record_event() od A1 a podle výsledku pošle webhook."""
import json
import sqlite3

from app.services.errors import DomainError
from app.services.occupancy import record_event
from app.services.webhooks import WebhookManager


def ingest_event(conn: sqlite3.Connection, webhooks: WebhookManager, lot_id: str, *, event_id: str,
                 event_type: str, timestamp: str, value: int | None, source: str | None) -> dict:
    stored = conn.execute("SELECT response_json FROM events WHERE event_id = ?", (event_id,)).fetchone()
    duplicate = stored is not None
    if duplicate and json.loads(stored["response_json"]).get("lotId", lot_id) != lot_id:
        raise DomainError("DUPLICATE_EVENT_ID", f"eventId '{event_id}' už patří události jiného parkoviště.", 409)

    result = record_event(conn, lot_id, event_id, event_type, timestamp, value, source)

    # Duplicitní událost nic nezměnila, takže se webhook neposílá podruhé.
    if result.get("changed") and not duplicate:
        webhooks.notify_occupancy_changed(result)
    return result
