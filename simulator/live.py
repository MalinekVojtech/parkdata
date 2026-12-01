"""Živý simulátor – posílá události příjezdů a odjezdů, aby se na prezentaci něco hýbalo.

Režimy:
  --mode api     posílá POST /api/v1/lots/{id}/events na API od A2 (s X-API-Key)
  --mode direct  zapisuje rovnou do databáze (když API od A2 ještě není hotové)

Příklady:
  python -m simulator.live --mode direct
  python -m simulator.live --mode api --url http://localhost:8000 --api-key tajny-klic
  python -m simulator.live --mode api --scenario fill --lot palladium   # rychle zaplní parkoviště
"""
import argparse
import json
import os
import random
import time
import urllib.error
import urllib.request
import uuid

from app.data.seed_data import LOTS, lot_kind
from app.services.timeutils import to_iso, utcnow
from simulator.profiles import occupancy_ratio

SOURCE = "simulator"


class DirectSender:
    def __init__(self):
        from app.data.db import get_conn
        self.conn = get_conn()

    def occupied(self, lot_id: str) -> int:
        from app.services.occupancy import get_lot
        return get_lot(self.conn, lot_id)["occupied"]

    def send(self, lot_id: str, event: dict) -> tuple[int, dict]:
        from app.services.errors import DomainError
        from app.services.occupancy import record_event
        try:
            return 200, record_event(self.conn, lot_id, event["eventId"], event["type"],
                                     event["timestamp"], event.get("value"), event["source"])
        except DomainError as e:
            return e.http_status, e.to_dict()


class ApiSender:
    def __init__(self, base_url: str, api_key: str):
        self.base = base_url.rstrip("/") + "/api/v1"
        self.api_key = api_key

    def _request(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Content-Type": "application/json", "X-API-Key": self.api_key})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def occupied(self, lot_id: str) -> int:
        status, body = self._request("GET", f"/lots/{lot_id}")
        return body.get("occupied", 0) if status == 200 else 0

    def send(self, lot_id: str, event: dict) -> tuple[int, dict]:
        return self._request("POST", f"/lots/{lot_id}/events", event)


def make_event(event_type: str) -> dict:
    return {"eventId": f"sim-{uuid.uuid4()}", "type": event_type,
            "timestamp": to_iso(utcnow()), "source": SOURCE}


def run_normal(sender, interval: float) -> None:
    capacities = {lot[0]: lot[4] for lot in LOTS}
    while True:
        lot_id = random.choice(list(capacities))
        target = occupancy_ratio(lot_kind(lot_id), utcnow()) * capacities[lot_id]
        current = sender.occupied(lot_id)
        # směrem k typické obsazenosti, s trochou náhody
        event_type = "arrival" if current < target + random.gauss(0, 3) else "departure"
        status, body = sender.send(lot_id, make_event(event_type))
        print(f"{lot_id:15} {event_type:9} -> {status} {body.get('occupied', body.get('error', {}).get('code'))}")
        time.sleep(interval)


def run_fill(sender, lot_id: str, interval: float) -> None:
    print(f"Scénář: zaplňuji {lot_id} ...")
    while True:
        status, body = sender.send(lot_id, make_event("arrival"))
        print(f"{lot_id} arrival -> {status} {body.get('freeSpots', body.get('error', {}).get('code'))}")
        if status != 200:
            print("Parkoviště je plné, konec scénáře.")
            return
        time.sleep(interval)


def main() -> None:
    p = argparse.ArgumentParser(description="Živý simulátor provozu ParkData")
    p.add_argument("--mode", choices=["api", "direct"], default="api")
    p.add_argument("--url", default=os.getenv("PARKDATA_URL", "http://localhost:8000"))
    p.add_argument("--api-key", default=os.getenv("SIMULATOR_API_KEY", ""))
    p.add_argument("--interval", type=float, default=1.0, help="sekund mezi událostmi")
    p.add_argument("--scenario", choices=["normal", "fill"], default="normal")
    p.add_argument("--lot", default="palladium", help="parkoviště pro scénář fill")
    args = p.parse_args()

    sender = DirectSender() if args.mode == "direct" else ApiSender(args.url, args.api_key)
    if args.scenario == "fill":
        run_fill(sender, args.lot, min(args.interval, 0.3))
    else:
        run_normal(sender, args.interval)


if __name__ == "__main__":
    main()
