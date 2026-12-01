"""Integrační testy webhooků (A2): proti skutečnému HTTP serveru, který hraje odběratele."""
import hashlib
import hmac
import json
import time

import pytest

from app.services.webhooks import sign
from tests.conftest import B, SECRET, SIM


def post_event(client, event_id, type_="arrival", lot="palladium", value=None):
    body = {"eventId": event_id, "type": type_, "timestamp": "2026-12-01T08:14:02Z"}
    if value is not None:
        body["value"] = value
    return client.post(f"/api/v1/lots/{lot}/events", json=body, headers=SIM)


def register(client, receiver):
    r = client.post("/api/v1/webhooks", json={"url": receiver.url}, headers=B)
    assert r.status_code == 201, r.text
    return r.json()


def deliveries(client, sub_id):
    return client.get(f"/api/v1/webhooks/{sub_id}/deliveries", headers=B).json()


# ---- registrace ----

def test_signature_matches_documented_formula():
    body = b'{"event":"ping"}'
    expected = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert sign(SECRET, body) == expected


def test_register_sends_signed_ping_and_activates(client, receiver):
    webhook = register(client, receiver)
    assert webhook["id"].startswith("sub-") and webhook["status"] == "active" and webhook["url"] == receiver.url
    assert len(receiver.requests) == 1
    request = receiver.requests[0]
    headers = {k.lower(): v for k, v in request["headers"].items()}
    assert request["path"] == "/hooks/parkdata"
    assert headers["x-signature"] == sign(SECRET, request["body"])
    assert headers["x-event-id"].startswith("ping-") and headers["content-type"] == "application/json"
    assert json.loads(request["body"])["event"] == "ping"
    assert json.loads(request["body"])["subscriptionId"] == webhook["id"]


def test_register_requires_api_key(client, receiver):
    r = client.post("/api/v1/webhooks", json={"url": receiver.url})
    assert r.status_code == 401 and r.json()["error"]["code"] == "MISSING_API_KEY"
    assert client.get("/api/v1/webhooks").status_code == 401
    assert client.delete("/api/v1/webhooks/sub-1").status_code == 401
    assert client.get("/api/v1/webhooks/sub-1/deliveries").status_code == 401


def test_register_rejected_when_ping_gets_non_2xx(client, receiver):
    receiver.default_status = 500
    r = client.post("/api/v1/webhooks", json={"url": receiver.url}, headers=B)
    assert r.status_code == 422 and r.json()["error"]["code"] == "WEBHOOK_UNREACHABLE"
    assert r.json()["error"]["details"]["statusCode"] == 500
    assert client.get("/api/v1/webhooks", headers=B).json() == []


def test_register_rejected_when_nobody_listens(client):
    r = client.post("/api/v1/webhooks", json={"url": "http://127.0.0.1:9/hooks"}, headers=B)
    assert r.status_code == 422 and r.json()["error"]["code"] == "WEBHOOK_UNREACHABLE"
    assert r.json()["error"]["details"]["statusCode"] is None
    assert client.get("/api/v1/webhooks", headers=B).json() == []


@pytest.mark.parametrize("url", ["", "localhost:9000/hook", "ftp://example.com/x", "http://", "javascript:alert(1)", "x" * 3000])
def test_register_invalid_url(client, url):
    r = client.post("/api/v1/webhooks", json={"url": url}, headers=B)
    assert r.status_code == 422 and r.json()["error"]["code"] in {"INVALID_URL", "INVALID_BODY"}


def test_register_same_url_twice_is_idempotent(client, receiver):
    first = register(client, receiver)
    r = client.post("/api/v1/webhooks", json={"url": receiver.url}, headers=B)
    assert r.status_code == 200 and r.json()["id"] == first["id"]
    assert len(client.get("/api/v1/webhooks", headers=B).json()) == 1


def test_list_and_delete_webhook(client, receiver):
    webhook = register(client, receiver)
    assert client.get("/api/v1/webhooks", headers=B).json() == [webhook]
    assert client.delete(f"/api/v1/webhooks/{webhook['id']}", headers=B).status_code == 204
    assert client.get("/api/v1/webhooks", headers=B).json() == []
    again = client.delete(f"/api/v1/webhooks/{webhook['id']}", headers=B)
    assert again.status_code == 404 and again.json()["error"]["code"] == "WEBHOOK_NOT_FOUND"


@pytest.mark.parametrize("sub_id", ["sub-999", "sub-0"])
def test_unknown_subscription_is_404(client, sub_id):
    assert client.delete(f"/api/v1/webhooks/{sub_id}", headers=B).status_code == 404
    assert client.get(f"/api/v1/webhooks/{sub_id}/deliveries", headers=B).status_code == 404


def test_malformed_subscription_id_is_422(client):
    assert client.delete("/api/v1/webhooks/abc", headers=B).status_code == 422


# ---- doručování ----

def test_event_sends_signed_webhook(client, receiver):
    webhook = register(client, receiver)
    result = post_event(client, "evt-1").json()
    assert receiver.wait_for(lambda: receiver.events("lot.occupancy_changed"))
    request = receiver.requests[-1]
    headers = {k.lower(): v for k, v in request["headers"].items()}
    assert json.loads(request["body"]) == {
        "event": "lot.occupancy_changed", "lotId": "palladium", "occupied": result["occupied"],
        "capacity": result["capacity"], "freeSpots": result["freeSpots"], "timestamp": result["timestamp"]}
    assert headers["x-signature"] == sign(SECRET, request["body"])           # podpis sedí na přesné tělo
    assert headers["x-event-id"] == "parkdata-evt-1"
    assert receiver.wait_for(lambda: deliveries(client, webhook["id"])["items"][0]["status"] == "delivered")
    item = deliveries(client, webhook["id"])["items"][0]
    assert item["attempts"] == 1 and item["lastStatusCode"] == 200 and item["lastError"] is None


def test_unchanged_snapshot_does_not_send_webhook(client, receiver):
    register(client, receiver)
    current = client.get("/api/v1/lots/palladium").json()["occupied"]
    r = post_event(client, "same-state", "snapshot", value=current)
    assert r.json()["changed"] is False
    time.sleep(0.3)
    assert receiver.events("lot.occupancy_changed") == []


def test_duplicate_event_sends_webhook_only_once(client, receiver):
    register(client, receiver)
    post_event(client, "once")
    post_event(client, "once")
    post_event(client, "once")
    assert receiver.wait_for(lambda: receiver.events("lot.occupancy_changed"))
    time.sleep(0.3)
    assert len(receiver.events("lot.occupancy_changed")) == 1


def test_failed_event_sends_no_webhook(client, receiver):
    register(client, receiver)
    client.post("/api/v1/lots/forum-karlin/events", headers=SIM,
                json={"eventId": "f", "type": "snapshot", "timestamp": "2026-12-01T08:14:02Z", "value": 80})
    receiver.wait_for(lambda: receiver.events("lot.occupancy_changed"))
    count = len(receiver.events("lot.occupancy_changed"))
    assert post_event(client, "over", lot="forum-karlin").status_code == 409
    time.sleep(0.3)
    assert len(receiver.events("lot.occupancy_changed")) == count


def test_all_active_subscribers_get_the_webhook(client, receiver):
    from tests.conftest import Receiver
    second = Receiver()
    try:
        register(client, receiver)
        register(client, second)
        post_event(client, "two")
        assert receiver.wait_for(lambda: receiver.events("lot.occupancy_changed"))
        assert second.wait_for(lambda: second.events("lot.occupancy_changed"))
    finally:
        second.close()


def test_deleted_subscriber_gets_nothing(client, receiver):
    webhook = register(client, receiver)
    client.delete(f"/api/v1/webhooks/{webhook['id']}", headers=B)
    post_event(client, "gone")
    time.sleep(0.3)
    assert receiver.events("lot.occupancy_changed") == []


def test_retries_until_success_with_same_event_id(client, receiver):
    webhook = register(client, receiver)
    receiver.statuses = [500, 503]                      # dvakrát selže, potřetí projde
    post_event(client, "retry")
    assert receiver.wait_for(lambda: deliveries(client, webhook["id"])["items"][0]["status"] == "delivered")
    item = deliveries(client, webhook["id"])["items"][0]
    assert item["attempts"] == 3 and item["lastStatusCode"] == 200
    sent = [r for r in receiver.requests if json.loads(r["body"])["event"] != "ping"]
    assert len(sent) == 3
    assert {r["headers"]["X-Event-Id"] for r in sent} == {"parkdata-retry"}      # při opakování stejné id
    assert len({r["body"] for r in sent}) == 1                                    # i stejné tělo
    assert client.get("/api/v1/webhooks", headers=B).json()[0]["status"] == "active"


def test_subscriber_becomes_inactive_after_last_retry_fails(client, receiver):
    webhook = register(client, receiver)
    receiver.default_status = 500
    post_event(client, "doomed")
    assert receiver.wait_for(lambda: client.get("/api/v1/webhooks", headers=B).json()[0]["status"] == "inactive")
    item = deliveries(client, webhook["id"])["items"][0]
    assert item["status"] == "failed" and item["attempts"] == 5            # 1 pokus + 4 opakování (1 s, 10 s, 1 min, 5 min)
    assert item["lastStatusCode"] == 500 and "500" in item["lastError"] and item["nextAttemptAt"] is None

    sent_before = len(receiver.requests)
    post_event(client, "after", "departure")                                  # inactive odběratel už nic nedostane
    time.sleep(0.3)
    assert len(receiver.requests) == sent_before


def test_connection_errors_are_recorded(client, receiver):
    webhook = register(client, receiver)
    receiver.close()                                                            # odběratel přestane poslouchat
    post_event(client, "down")
    # Na Windows spojení na zavřený port čeká na timeout (1 s na pokus), proto delší limit
    # a řidší dotazování (jinak test narazí na rate limit 60/min a dostane 429).
    deadline = time.time() + 15
    item = None
    while time.time() < deadline:
        item = deliveries(client, webhook["id"])["items"][0]
        if item["status"] == "failed":
            break
        time.sleep(0.5)
    assert item["status"] == "failed" and item["lastStatusCode"] is None
    assert item["lastError"].startswith("Connect")      # ConnectError (Linux) / ConnectTimeout (Windows)


def test_reregistration_reactivates_inactive_subscriber(client, receiver):
    webhook = register(client, receiver)
    receiver.default_status = 500
    post_event(client, "boom")
    assert receiver.wait_for(lambda: client.get("/api/v1/webhooks", headers=B).json()[0]["status"] == "inactive")
    receiver.default_status = 200
    r = client.post("/api/v1/webhooks", json={"url": receiver.url}, headers=B)
    assert r.status_code == 200 and r.json()["id"] == webhook["id"] and r.json()["status"] == "active"


def test_event_response_does_not_wait_for_slow_subscriber(client, receiver):
    register(client, receiver)
    receiver.delay = 0.8
    started = time.perf_counter()
    assert post_event(client, "fast").status_code == 200
    assert time.perf_counter() - started < 0.5


def test_deliveries_are_paginated_newest_first(client, receiver):
    webhook = register(client, receiver)
    for i in range(3):
        post_event(client, f"p{i}")
    assert receiver.wait_for(lambda: len(receiver.events("lot.occupancy_changed")) == 3)
    page = client.get(f"/api/v1/webhooks/{webhook['id']}/deliveries", params={"pageSize": 2}, headers=B).json()
    assert page["total"] == 3 and page["totalPages"] == 2 and len(page["items"]) == 2
    assert [d["eventId"] for d in page["items"]] == ["parkdata-p2", "parkdata-p1"]


def test_pending_deliveries_resume_after_restart(db_path, receiver):
    from fastapi.testclient import TestClient
    from app.api.main import create_app
    from app.data.db import get_conn
    from tests.conftest import make_settings

    with TestClient(create_app(make_settings(db_path))) as first:
        webhook = register(first, receiver)
        conn = get_conn(db_path)
        with conn:                      # doručení, které se při minulém běhu nestihlo
            conn.execute(
                "INSERT INTO deliveries (webhook_id, event_id, event, payload, status, created_at, next_attempt_at) "
                "VALUES (?, 'parkdata-old', 'lot.occupancy_changed', '{\"event\":\"lot.occupancy_changed\"}', "
                "'pending', '2026-12-01T08:00:00Z', '2026-12-01T08:00:00Z')", (int(webhook["id"][4:]),))
        conn.close()
    with TestClient(create_app(make_settings(db_path))):
        assert receiver.wait_for(lambda: any(r["headers"].get("X-Event-Id") == "parkdata-old" for r in receiver.requests))
