"""Práce s časem: ukládáme UTC, den v týdnu a 15min úsek počítáme v Europe/Prague."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo  # na Windows je potřeba balíček tzdata (je v requirements.txt)

PRAGUE = ZoneInfo("Europe/Prague")
SLOT_MINUTES = 15


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_utc(text: str) -> datetime:
    """'2026-12-01T08:15:00Z' -> datetime v UTC. Čas bez zóny odmítne (ValueError)."""
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Čas musí mít časovou zónu (např. Z na konci).")
    return dt.astimezone(timezone.utc)


def to_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def weekday_slot(dt: datetime) -> tuple[int, int]:
    """Vrátí (den v týdnu 0–6, 15min úsek 0–95) podle pražského času."""
    local = dt.astimezone(PRAGUE)
    return local.weekday(), (local.hour * 60 + local.minute) // SLOT_MINUTES
