"""Integrační testy endpointů /lots (A2): platné i neplatné vstupy."""
from datetime import timedelta

import pytest

from app.services.timeutils import to_iso, utcnow
from tests.conftest import SIM


def error_code(response):
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "details"}
    return body["error"]["code"]


def event(event_id, type_="arrival", value=None, ts="2026-12-01T08:14:02Z"):
    body = {"eventId": event_id, "type": type_, "timestamp": ts}
    if value is not None:
        body["value"] = value
    return body


# ---- GET /lots ----

def test_list_default_sorted_by_name(client):
    r = client.get("/api/v1/lots")
    assert r.status_code == 200
    body = r.json()
    names = [lot["name"] for lot in body["items"]]
    assert names == sorted(names) and body["total"] == 7 and body["totalPages"] == 1
    assert all(lot["distanceM"] is None for lot in body["items"])
    lot = body["items"][0]
    assert lot["freeSpots"] == lot["capacity"] - lot["occupied"]


def test_list_near_filters_and_sorts_by_distance(client):
    r = client.get("/api/v1/lots", params={"near": "50.0893,14.4290", "radius": 1500})
    items = r.json()["items"]
    assert items[0]["id"] == "palladium" and items[0]["distanceM"] < 10
    distances = [lot["distanceM"] for lot in items]
    assert distances == sorted(distances) and all(d <= 1500 for d in distances)
    assert "dejvicka" not in [lot["id"] for lot in items]      # je to přes 4 km


def test_list_near_default_radius_and_radius_limits(client):
    default = client.get("/api/v1/lots", params={"near": "50.0893,14.4290"}).json()
    explicit = client.get("/api/v1/lots", params={"near": "50.0893,14.4290", "radius": 1500}).json()
    assert default["items"] == explicit["items"]
    assert client.get("/api/v1/lots", params={"near": "50.0893,14.4290", "radius": 20000}).json()["total"] == 7


def test_list_sort_free_and_name(client):
    free = [lot["freeSpots"] for lot in client.get("/api/v1/lots", params={"sort": "free"}).json()["items"]]
    assert free == sorted(free, reverse=True)
    names = [lot["name"] for lot in client.get("/api/v1/lots", params={"sort": "name"}).json()["items"]]
    assert names == sorted(names)


def test_list_pagination(client):
    first = client.get("/api/v1/lots", params={"pageSize": 3}).json()
    second = client.get("/api/v1/lots", params={"pageSize": 3, "page": 2}).json()
    last = client.get("/api/v1/lots", params={"pageSize": 3, "page": 3}).json()
    beyond = client.get("/api/v1/lots", params={"pageSize": 3, "page": 4}).json()
    assert (len(first["items"]), len(second["items"]), len(last["items"]), beyond["items"]) == (3, 3, 1, [])
    assert first["totalPages"] == 3 and first["total"] == 7
    ids = [lot["id"] for page in (first, second, last) for lot in page["items"]]
    assert len(set(ids)) == 7


@pytest.mark.parametrize("params", [
    {"near": "91,14.4"}, {"near": "-91,14.4"}, {"near": "50,181"}, {"near": "50,-181"},
    {"near": "abc"}, {"near": "50.1"}, {"near": "50,14,3"},
    {"near": "50,14", "radius": 0}, {"near": "50,14", "radius": 20001}, {"near": "50,14", "radius": "x"},
    {"radius": 500}, {"sort": "distance"}, {"sort": "random"},
    {"page": 0}, {"pageSize": 0}, {"pageSize": 101},
])
def test_list_invalid_params_are_422(client, params):
    r = client.get("/api/v1/lots", params=params)
    assert r.status_code == 422
    assert error_code(r) == "INVALID_PARAMETER"


def test_list_boundary_values_are_accepted(client):
    for params in ({"near": "90,180"}, {"near": "-90,-180", "radius": 1}, {"near": "50,14", "radius": 20000},
                   {"pageSize": 100}):
        assert client.get("/api/v1/lots", params=params).status_code == 200


# ---- GET /lots/{id} ----

def test_lot_detail(client):
    r = client.get("/api/v1/lots/palladium")
    assert r.status_code == 200
    assert {"id", "name", "lat", "lon", "capacity", "address", "occupied", "freeSpots"} <= set(r.json())


def test_lot_detail_not_found(client):
    r = client.get("/api/v1/lots/xyz")
    assert r.status_code == 404 and error_code(r) == "LOT_NOT_FOUND"


# ---- GET /lots/{id}/forecast ----

def test_forecast_with_history(client):
    at = to_iso(utcnow() + timedelta(minutes=30))
    r = client.get("/api/v1/lots/palladium/forecast", params={"at": at})
    body = r.json()
    assert r.status_code == 200 and body["lotId"] == "palladium" and body["at"] == at
    assert 0 <= body["freeProbability"] <= 1 and body["lowConfidence"] is False
    assert body["basis"]["minutesAhead"] in (29, 30) and body["basis"]["tauMinutes"] == 30


def test_forecast_without_at_means_now(client):
    r = client.get("/api/v1/lots/palladium/forecast")
    assert r.status_code == 200 and r.json()["basis"]["minutesAhead"] == 0


def test_forecast_low_confidence_when_history_missing(client):
    # nové parkoviště nemá žádnou historii
    from app.data.db import get_conn
    conn = get_conn(client.app.state.settings.db_path)
    with conn:
        conn.execute("INSERT INTO lots (id, name, lat, lon, capacity, address) VALUES "
                     "('nove', 'Nové', 50.0, 14.4, 10, NULL)")
    conn.close()
    r = client.get("/api/v1/lots/nove/forecast")
    assert r.status_code == 200 and r.json()["lowConfidence"] is True


@pytest.mark.parametrize("at", [
    "tomorrow", "2026-12-01", "2026-12-01T08:15:00",          # bez zóny
    to_iso(utcnow() + timedelta(hours=24, minutes=5)),         # víc než 24 h dopředu
    to_iso(utcnow() - timedelta(hours=1)),                     # minulost
])
def test_forecast_invalid_time_is_422(client, at):
    r = client.get("/api/v1/lots/palladium/forecast", params={"at": at})
    assert r.status_code == 422 and error_code(r) == "INVALID_PARAMETER"
    assert r.json()["error"]["details"]["param"] == "at"


def test_forecast_24h_boundary_is_ok(client):
    at = to_iso(utcnow() + timedelta(hours=23, minutes=59))
    assert client.get("/api/v1/lots/palladium/forecast", params={"at": at}).status_code == 200


def test_forecast_unknown_lot_is_404_even_with_bad_time(client):
    r = client.get("/api/v1/lots/xyz/forecast", params={"at": "blbost"})
    assert r.status_code == 404 and error_code(r) == "LOT_NOT_FOUND"


# ---- POST /lots/{id}/events ----

def test_event_requires_api_key(client):
    r = client.post("/api/v1/lots/palladium/events", json=event("e1"))
    assert r.status_code == 401 and error_code(r) == "MISSING_API_KEY"


def test_event_wrong_api_key(client):
    r = client.post("/api/v1/lots/palladium/events", json=event("e1"), headers={"X-API-Key": "spatny"})
    assert r.status_code == 401 and error_code(r) == "INVALID_API_KEY"


def test_wrong_api_key_is_rejected_even_for_reads(client):
    r = client.get("/api/v1/lots", headers={"X-API-Key": "spatny"})
    assert r.status_code == 401 and error_code(r) == "INVALID_API_KEY"


def test_event_arrival_and_departure_change_occupancy(client):
    before = client.get("/api/v1/lots/palladium").json()["occupied"]
    r = client.post("/api/v1/lots/palladium/events", json=event("e-arr", "arrival"), headers=SIM)
    assert r.status_code == 200
    body = r.json()
    assert body["occupied"] == before + 1 and body["changed"] is True and body["freeSpots"] == body["capacity"] - before - 1
    r = client.post("/api/v1/lots/palladium/events", json=event("e-dep", "departure"), headers=SIM)
    assert r.json()["occupied"] == before
    assert client.get("/api/v1/lots/palladium").json()["occupied"] == before


def test_event_with_value_and_snapshot(client):
    assert client.post("/api/v1/lots/quadrio/events", json=event("e-snap", "snapshot", 100), headers=SIM).json()["occupied"] == 100
    assert client.post("/api/v1/lots/quadrio/events", json=event("e-3", "arrival", 3), headers=SIM).json()["occupied"] == 103


def test_event_duplicate_returns_same_response_and_changes_nothing(client):
    first = client.post("/api/v1/lots/palladium/events", json=event("dup"), headers=SIM)
    occupied = client.get("/api/v1/lots/palladium").json()["occupied"]
    again = client.post("/api/v1/lots/palladium/events", json=event("dup"), headers=SIM)
    assert again.status_code == 200 and again.json() == first.json()
    assert client.get("/api/v1/lots/palladium").json()["occupied"] == occupied


def test_event_same_id_on_other_lot_is_409(client):
    client.post("/api/v1/lots/palladium/events", json=event("dup2"), headers=SIM)
    r = client.post("/api/v1/lots/quadrio/events", json=event("dup2"), headers=SIM)
    assert r.status_code == 409 and error_code(r) == "DUPLICATE_EVENT_ID"


def test_event_arrival_on_full_lot_is_capacity_exceeded(client):
    client.post("/api/v1/lots/forum-karlin/events", json=event("fill", "snapshot", 80), headers=SIM)
    r = client.post("/api/v1/lots/forum-karlin/events", json=event("over"), headers=SIM)
    assert r.status_code == 409 and error_code(r) == "CAPACITY_EXCEEDED"
    assert r.json()["error"]["details"] == {"occupied": 80, "capacity": 80}


def test_event_departure_from_empty_lot_is_409(client):
    client.post("/api/v1/lots/forum-karlin/events", json=event("empty", "snapshot", 0), headers=SIM)
    r = client.post("/api/v1/lots/forum-karlin/events", json=event("out", "departure"), headers=SIM)
    assert r.status_code == 409 and error_code(r) == "INVALID_EVENT"


def test_event_unknown_lot_is_404(client):
    r = client.post("/api/v1/lots/xyz/events", json=event("e404"), headers=SIM)
    assert r.status_code == 404 and error_code(r) == "LOT_NOT_FOUND"


@pytest.mark.parametrize("body", [
    {"type": "arrival", "timestamp": "2026-12-01T08:14:02Z"},                                  # chybí eventId
    {"eventId": "", "type": "arrival", "timestamp": "2026-12-01T08:14:02Z"},
    {"eventId": "e", "type": "teleport", "timestamp": "2026-12-01T08:14:02Z"},                 # neznámý typ
    {"eventId": "e", "timestamp": "2026-12-01T08:14:02Z"},                                     # chybí typ
    {"eventId": "e", "type": "arrival"},                                                       # chybí čas
    {"eventId": "e", "type": "arrival", "timestamp": "2026-12-01T08:14:02Z", "value": "3"},    # value není číslo
    {"eventId": "e", "type": "arrival", "timestamp": "2026-12-01T08:14:02Z", "value": 1.5},
    {"eventId": "e", "type": "arrival", "timestamp": "2026-12-01T08:14:02Z", "value": True},
    {"eventId": "e", "type": "arrival", "timestamp": "2026-12-01T08:14:02Z", "value": -1},
    {"eventId": "e", "type": "arrival", "timestamp": "2026-12-01T08:14:02Z", "value": 0},      # příjezd 0 aut
    {"eventId": "e", "type": "snapshot", "timestamp": "2026-12-01T08:14:02Z", "value": 9999},  # nad kapacitu
    {"eventId": "e", "type": "arrival", "timestamp": "dnes odpoledne"},
    {"eventId": "e", "type": "arrival", "timestamp": "2026-12-01T08:14:02"},                   # bez zóny
])
def test_event_invalid_input_is_422(client, body):
    r = client.post("/api/v1/lots/palladium/events", json=body, headers=SIM)
    assert r.status_code == 422, r.text
    assert error_code(r) in {"INVALID_BODY", "INVALID_EVENT"}


def test_event_malformed_json_is_400(client):
    r = client.post("/api/v1/lots/palladium/events", content="{nejde to", headers={**SIM, "Content-Type": "application/json"})
    assert r.status_code == 400 and error_code(r) == "INVALID_JSON"


def test_event_default_source_is_client_name(client):
    from app.data.db import get_conn
    client.post("/api/v1/lots/palladium/events", json=event("src1"), headers=SIM)
    conn = get_conn(client.app.state.settings.db_path)
    assert conn.execute("SELECT source FROM events WHERE event_id = 'src1'").fetchone()["source"] == "simulator"


# ---- obecné chování ----

def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_unknown_route_and_method_use_error_format(client):
    r = client.get("/api/v1/neexistuje")
    assert r.status_code == 404 and error_code(r) == "NOT_FOUND"
    r = client.delete("/api/v1/lots/palladium")
    assert r.status_code == 405 and error_code(r) == "METHOD_NOT_ALLOWED"


def test_unexpected_error_is_500_without_leaking_details(client, monkeypatch):
    import app.api.lots as lots_router
    monkeypatch.setattr(lots_router, "get_lot", lambda *a: 1 / 0)
    from fastapi.testclient import TestClient
    quiet = TestClient(client.app, raise_server_exceptions=False)
    r = quiet.get("/api/v1/lots/palladium")
    assert r.status_code == 500 and error_code(r) == "INTERNAL_ERROR" and "division" not in r.text


def test_rate_limit_returns_429_with_retry_after(db_path):
    from fastapi.testclient import TestClient
    from app.api.main import create_app
    from tests.conftest import B, make_settings
    with TestClient(create_app(make_settings(db_path, default_rate_limit=3))) as c:
        statuses = [c.get("/api/v1/lots", headers=B).status_code for _ in range(4)]
        assert statuses == [200, 200, 200, 429]
        r = c.get("/api/v1/lots", headers=B)
        assert error_code(r) == "RATE_LIMITED" and 1 <= int(r.headers["Retry-After"]) <= 60
        assert r.json()["error"]["details"]["limit"] == 3
        # jiný klient má vlastní počítadlo, /health se nelimituje
        assert c.get("/api/v1/lots").status_code == 200
        assert c.get("/health").status_code == 200


def test_rate_limit_headers_on_success(client):
    r = client.get("/api/v1/lots")
    assert r.headers["X-RateLimit-Limit"] == "60" and r.headers["X-RateLimit-Remaining"] == "59"
    assert client.get("/api/v1/lots", headers=SIM).headers["X-RateLimit-Limit"] == "1000"
