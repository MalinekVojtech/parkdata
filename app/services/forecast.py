"""Předpověď obsazenosti (A1).

    ô(t) = h(t) + (o_teď − h(teď)) · e^(−Δt / τ)

h(t)    … historický průměr pro stejný den v týdnu a 15min úsek
o_teď   … aktuální obsazenost
Δt      … za kolik minut je čas t
τ       … jak rychle slábne vliv aktuální odchylky (30 min)
"""
import math
import sqlite3
from datetime import datetime

from app.services.occupancy import get_lot
from app.services.timeutils import to_iso, utcnow, weekday_slot

TAU_MINUTES = 30        # po 30 min zbývá ~37 % odchylky, po 1 h ~14 %, po 2 h ~2 %
MIN_SAMPLES = 3         # méně vzorků v úseku = historie chybí
LOW_CONF_SIGMA = 0.15   # nejistota bez historie: 15 % kapacity


def slot_stats(conn: sqlite3.Connection, lot_id: str, when: datetime) -> tuple[float, float, int] | None:
    """Průměr a směrodatná odchylka obsazenosti v daném dni a 15min úseku."""
    weekday, slot = weekday_slot(when)
    row = conn.execute(
        "SELECT COUNT(*) AS n, AVG(occupied_after) AS avg, "
        "AVG(occupied_after * occupied_after) AS avg_sq "
        "FROM events WHERE lot_id = ? AND weekday = ? AND slot = ?",
        (lot_id, weekday, slot),
    ).fetchone()
    if row["n"] < MIN_SAMPLES:
        return None
    variance = max(row["avg_sq"] - row["avg"] ** 2, 0.0)
    return row["avg"], math.sqrt(variance), row["n"]


def free_probability(predicted: float, sigma: float, capacity: int) -> float:
    """P(obsazenost < kapacita) při normálním rozdělení N(predicted, sigma)."""
    z = (capacity - 0.5 - predicted) / sigma
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def forecast(conn: sqlite3.Connection, lot_id: str, at: datetime, now: datetime | None = None) -> dict:
    lot = get_lot(conn, lot_id)
    capacity, o_now = lot["capacity"], lot["occupied"]
    now = now or utcnow()
    delta_min = max((at - now).total_seconds() / 60, 0.0)
    decay = math.exp(-delta_min / TAU_MINUTES)

    h_at = slot_stats(conn, lot_id, at)
    h_now = slot_stats(conn, lot_id, now)

    if h_at is None or h_now is None:
        # Historie chybí -> jen aktuální stav, nejistota roste s výhledem
        predicted = float(o_now)
        sigma = LOW_CONF_SIGMA * capacity * math.sqrt(1 - decay ** 2)
        low_confidence = True
        historical = None
    else:
        historical = h_at[0]
        predicted = h_at[0] + (o_now - h_now[0]) * decay
        sigma = h_at[1] * math.sqrt(1 - decay ** 2)   # blízko "teď" jsme si jistí
        low_confidence = False

    predicted = min(max(predicted, 0.0), float(capacity))  # nikdy pod 0 ani nad kapacitu

    if delta_min < 1 or sigma < 0.5:
        probability = 1.0 if predicted <= capacity - 1 else 0.0
    else:
        probability = free_probability(predicted, sigma, capacity)

    return {
        "lotId": lot_id,
        "at": to_iso(at),
        "capacity": capacity,
        "predictedOccupied": round(predicted),
        "predictedFree": capacity - round(predicted),
        "freeProbability": round(probability, 3),
        "lowConfidence": low_confidence,
        "basis": {
            "currentOccupied": o_now,
            "historicalAverage": None if historical is None else round(historical, 1),
            "minutesAhead": round(delta_min),
            "tauMinutes": TAU_MINUTES,
        },
    }
