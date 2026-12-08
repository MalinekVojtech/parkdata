"""Omezení počtu požadavků (A2): posuvné okno v paměti, zvlášť pro každého klienta."""
import math
import threading
import time
from collections import deque


class RateLimiter:
    def __init__(self, window: float = 60.0, clock=time.monotonic):
        self.window = window
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, identity: str, limit: int) -> tuple[bool, int, int]:
        """Zapíše požadavek. Vrátí (povoleno, zbývá požadavků, za kolik sekund to jde znovu)."""
        now = self._clock()
        with self._lock:
            if len(self._hits) > 10_000:           # ať paměť neroste donekonečna (hodně IP adres)
                self._sweep(now)
            hits = self._hits.setdefault(identity, deque())
            while hits and now - hits[0] >= self.window:
                hits.popleft()
            if len(hits) >= limit:
                retry_after = max(1, math.ceil(self.window - (now - hits[0])))
                return False, 0, retry_after
            hits.append(now)
            return True, limit - len(hits), 0

    def _sweep(self, now: float) -> None:
        for identity in [i for i, h in self._hits.items() if not h or now - h[-1] >= self.window]:
            del self._hits[identity]
