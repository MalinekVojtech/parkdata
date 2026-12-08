"""Připojení k SQLite databázi a schéma tabulek (A1)."""
import os
import sqlite3
from pathlib import Path

try:  # načte .env, aby reset_data a simulátor používaly stejnou databázi jako API
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Cesta k databázi jde nastavit proměnnou prostředí PARKDATA_DB (viz .env.example)
DB_PATH = os.getenv("PARKDATA_DB", str(Path(__file__).resolve().parents[2] / "parkdata.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS lots (
    id        TEXT PRIMARY KEY,              -- slug, např. 'palladium'
    name      TEXT NOT NULL,
    lat       REAL NOT NULL,
    lon       REAL NOT NULL,
    capacity  INTEGER NOT NULL CHECK (capacity > 0),
    address   TEXT,
    occupied  INTEGER NOT NULL DEFAULT 0     -- aktuální obsazenost (počítaná z událostí)
              CHECK (occupied >= 0)
);

CREATE TABLE IF NOT EXISTS events (
    event_id       TEXT PRIMARY KEY,         -- unikátní -> deduplikace
    lot_id         TEXT NOT NULL REFERENCES lots(id),
    type           TEXT NOT NULL CHECK (type IN ('arrival', 'departure', 'snapshot')),
    value          INTEGER,                  -- počet aut (arrival/departure) nebo stav (snapshot)
    timestamp      TEXT NOT NULL,            -- UTC, ISO 8601 se Z
    weekday        INTEGER NOT NULL,         -- 0 = pondělí, v čase Europe/Prague
    slot           INTEGER NOT NULL,         -- 15min úsek dne 0..95, v čase Europe/Prague
    occupied_after INTEGER NOT NULL,         -- obsazenost po zpracování události
    source         TEXT,
    response_json  TEXT NOT NULL             -- odpověď z prvního zpracování (pro duplicity)
);

CREATE INDEX IF NOT EXISTS idx_events_lot_slot ON events (lot_id, weekday, slot);
"""


def get_conn(path: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def reset_db(conn: sqlite3.Connection) -> None:
    conn.executescript("DROP TABLE IF EXISTS events; DROP TABLE IF EXISTS lots;")
    init_db(conn)
