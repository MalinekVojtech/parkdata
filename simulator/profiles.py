"""Typický průběh obsazenosti během dne (0.0–1.0). Používá generátor historie i živý simulátor."""
import math
from datetime import datetime

from app.services.timeutils import PRAGUE


def _bump(hour: float, center: float, width: float) -> float:
    return math.exp(-((hour - center) / width) ** 2)


def _workday(hour: float) -> float:
    # hladký "kopec" 8:00–17:00 (ranní špička nájezdu a odpolední odjezdy)
    return 1 / (1 + math.exp(-(hour - 8) * 3)) * 1 / (1 + math.exp((hour - 17) * 1.5))


def occupancy_ratio(kind: str, when: datetime) -> float:
    local = when.astimezone(PRAGUE)
    hour = local.hour + local.minute / 60
    weekend = local.weekday() >= 5
    if kind == "mall":
        if weekend:
            ratio = 0.10 + 0.75 * _bump(hour, 14, 3)
        else:
            ratio = 0.10 + 0.40 * _bump(hour, 13, 3) + 0.35 * _bump(hour, 18, 1.5)
    else:  # office
        if weekend:
            ratio = 0.10 + 0.15 * _bump(hour, 13, 3)
        else:
            ratio = 0.10 + 0.75 * _workday(hour) + 0.10 * _bump(hour, 12.5, 0.7)
    return min(max(ratio, 0.0), 1.0)
