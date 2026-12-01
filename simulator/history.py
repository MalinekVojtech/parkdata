"""Vygeneruje historii obsazenosti za několik týdnů (snapshot každých 15 min)."""
import random
from datetime import timedelta

from app.data.seed_data import LOTS, lot_kind
from app.services.occupancy import insert_history
from app.services.timeutils import SLOT_MINUTES, utcnow
from simulator.profiles import occupancy_ratio


def generate_history(conn, weeks: int = 4, seed: int = 42, noise: float = 0.05) -> int:
    rng = random.Random(seed)  # stejný seed = stejná data (opakovatelná prezentace)
    end = utcnow().replace(second=0, microsecond=0)
    end -= timedelta(minutes=end.minute % SLOT_MINUTES)
    start = end - timedelta(weeks=weeks)
    total = 0
    for lot_id, _name, _lat, _lon, capacity, _addr, _kind in LOTS:
        samples = []
        t = start
        while t <= end:
            ratio = occupancy_ratio(lot_kind(lot_id), t) + rng.gauss(0, noise)
            occupied = min(max(round(ratio * capacity), 0), capacity)
            samples.append((t, occupied))
            t += timedelta(minutes=SLOT_MINUTES)
        insert_history(conn, lot_id, samples)
        total += len(samples)
    return total
