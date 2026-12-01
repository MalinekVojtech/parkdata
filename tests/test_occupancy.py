"""Unit testy událostí a deduplikace. Spuštění: pytest"""
import pytest

from app.data.db import get_conn, init_db
from app.services.errors import DomainError
from app.services.occupancy import get_lot, record_event

TS = "2026-12-01T08:14:02Z"


@pytest.fixture
def conn():
    c = get_conn(":memory:")
    init_db(c)
    c.execute("INSERT INTO lots (id, name, lat, lon, capacity, address, occupied) "
              "VALUES ('mini', 'Mini', 50.0, 14.4, 2, '', 0)")
    c.commit()
    return c


def test_arrival_increases_occupancy(conn):
    result = record_event(conn, "mini", "e1", "arrival", TS)
    assert result["occupied"] == 1
    assert result["changed"] is True


def test_duplicate_event_processed_once(conn):
    first = record_event(conn, "mini", "e1", "arrival", TS)
    second = record_event(conn, "mini", "e1", "arrival", TS)
    assert first == second
    assert get_lot(conn, "mini")["occupied"] == 1


def test_arrival_to_full_lot_fails(conn):
    record_event(conn, "mini", "e1", "arrival", TS)
    record_event(conn, "mini", "e2", "arrival", TS)
    with pytest.raises(DomainError) as err:
        record_event(conn, "mini", "e3", "arrival", TS)
    assert err.value.code == "CAPACITY_EXCEEDED"


def test_departure_from_empty_fails(conn):
    with pytest.raises(DomainError) as err:
        record_event(conn, "mini", "e1", "departure", TS)
    assert err.value.code == "INVALID_EVENT"


def test_unknown_lot(conn):
    with pytest.raises(DomainError) as err:
        record_event(conn, "neexistuje", "e1", "arrival", TS)
    assert err.value.code == "LOT_NOT_FOUND"


def test_unknown_type(conn):
    with pytest.raises(DomainError) as err:
        record_event(conn, "mini", "e1", "teleport", TS)
    assert err.value.code == "INVALID_EVENT"
