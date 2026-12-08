"""Jednotkové testy pomocných částí A2: limit požadavků, vzdálenost, vstupy."""
from datetime import datetime, timedelta, timezone

import pytest

from app.services.api_inputs import parse_forecast_time, parse_near
from app.services.errors import DomainError
from app.services.geo import haversine_m
from app.services.ratelimit import RateLimiter


def test_rate_limiter_blocks_after_limit_and_recovers():
    now = [0.0]
    limiter = RateLimiter(window=60, clock=lambda: now[0])
    assert [limiter.hit("a", 3)[0] for _ in range(3)] == [True, True, True]
    allowed, remaining, retry = limiter.hit("a", 3)
    assert (allowed, remaining, retry) == (False, 0, 60)
    now[0] = 45
    assert limiter.hit("a", 3) == (False, 0, 15)
    now[0] = 60.5                                     # první požadavek vypadl z okna
    assert limiter.hit("a", 3)[0] is True


def test_rate_limiter_counts_clients_separately_and_reports_remaining():
    limiter = RateLimiter(clock=lambda: 0.0)
    assert limiter.hit("a", 2) == (True, 1, 0)
    assert limiter.hit("b", 2) == (True, 1, 0)
    assert limiter.hit("a", 2) == (True, 0, 0)
    assert limiter.hit("a", 2)[0] is False and limiter.hit("b", 2)[0] is True


def test_haversine_known_distances():
    assert haversine_m(50.0, 14.0, 50.0, 14.0) == 0
    assert haversine_m(50.0, 14.0, 51.0, 14.0) == pytest.approx(111_195, rel=0.001)     # 1° šířky
    palladium_to_quadrio = haversine_m(50.0893, 14.4290, 50.0817, 14.4196)
    # ručně: 0,0076° šířky ≈ 845 m, 0,0094° délky ≈ 670 m  ->  odmocnina ze součtu čtverců ≈ 1079 m
    assert palladium_to_quadrio == pytest.approx(1079, abs=5)


def test_parse_near():
    assert parse_near("50.08,14.42") == (50.08, 14.42)
    assert parse_near("-90,180") == (-90.0, 180.0)
    for bad in ("", "50", "a,b", "91,0", "0,181", "1,2,3"):
        with pytest.raises(DomainError) as e:
            parse_near(bad)
        assert e.value.http_status == 422 and e.value.code == "INVALID_PARAMETER"


def test_parse_forecast_time_window():
    now = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
    assert parse_forecast_time(None, now) == now
    assert parse_forecast_time("2026-12-01T08:15:00Z", now) == now + timedelta(minutes=15)
    assert parse_forecast_time("2026-12-01T09:15:00+01:00", now) == now + timedelta(minutes=15)   # zóna se převede na UTC
    assert parse_forecast_time("2026-12-02T08:00:00Z", now)                                       # přesně 24 h je ještě OK
    for bad in ("2026-12-02T08:00:01Z", "2026-12-01T07:00:00Z", "2026-12-01T08:15:00", "kdysi"):
        with pytest.raises(DomainError):
            parse_forecast_time(bad, now)
