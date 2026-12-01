"""Unit testy předpovědi. Spuštění: pytest"""
from datetime import datetime, timedelta, timezone

import pytest

from app.data.db import get_conn, init_db
from app.services.forecast import forecast
from app.services.occupancy import insert_history

# Úterý 1. 12. 2026 08:00 UTC = 09:00 v Praze
NOW = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


@pytest.fixture
def conn():
    c = get_conn(":memory:")
    init_db(c)
    c.execute("INSERT INTO lots (id, name, lat, lon, capacity, address, occupied) "
              "VALUES ('test', 'Test', 50.0, 14.4, 200, '', 0)")
    c.commit()
    return c


def set_occupied(conn, value):
    conn.execute("UPDATE lots SET occupied = ? WHERE id = 'test'", (value,))
    conn.commit()


def add_history(conn, value_now_slot, value_later_slot):
    """4 minulá úterý: v čase NOW hodnota A, v čase NOW+3h hodnota B (s malým rozptylem)."""
    samples = []
    for week in range(1, 5):
        base = NOW - timedelta(weeks=week)
        samples.append((base, value_now_slot + (week % 2) * 4 - 2))
        samples.append((base + timedelta(hours=3), value_later_slot + (week % 2) * 4 - 2))
    insert_history(conn, "test", samples)


def test_empty_history_returns_low_confidence(conn):
    set_occupied(conn, 50)
    result = forecast(conn, "test", NOW + timedelta(hours=1), now=NOW)
    assert result["lowConfidence"] is True
    assert result["predictedOccupied"] == 50


def test_horizon_zero_equals_current_state(conn):
    add_history(conn, 100, 60)
    set_occupied(conn, 150)
    result = forecast(conn, "test", NOW, now=NOW)
    assert result["lowConfidence"] is False
    assert result["predictedOccupied"] == 150


def test_horizon_3h_returns_to_history(conn):
    add_history(conn, 100, 60)
    set_occupied(conn, 150)   # teď o 50 víc než obvykle
    result = forecast(conn, "test", NOW + timedelta(hours=3), now=NOW)
    # e^(-180/30) ≈ 0.0025 -> odchylka skoro zmizela
    assert result["predictedOccupied"] == pytest.approx(60, abs=1)


def test_full_lot_has_zero_probability_now(conn):
    add_history(conn, 200, 200)
    set_occupied(conn, 200)
    result = forecast(conn, "test", NOW, now=NOW)
    assert result["predictedFree"] == 0
    assert result["freeProbability"] == 0.0


def test_prediction_never_exceeds_capacity(conn):
    add_history(conn, 100, 195)
    set_occupied(conn, 200)
    result = forecast(conn, "test", NOW + timedelta(minutes=15), now=NOW)
    assert 0 <= result["predictedOccupied"] <= 200
