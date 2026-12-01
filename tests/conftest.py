"""Společné pomůcky pro testy API (A2)."""
import json
import shutil
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.config import Settings
from app.data.db import get_conn, init_db
from app.data.seed_data import seed_lots
from simulator.history import generate_history

SIM_KEY = "test-sim-key"
B_KEY = "test-b-key"
SECRET = "test-secret"
SIM = {"X-API-Key": SIM_KEY}
B = {"X-API-Key": B_KEY}


def make_settings(db_path: str, **overrides) -> Settings:
    values = dict(
        db_path=db_path,
        api_keys={SIM_KEY: "simulator", B_KEY: "kam-zaparkovat"},
        webhook_secret=SECRET,
        rate_limits={"simulator": 1000},
        default_rate_limit=60,
        webhook_retry_delays=(0.05, 0.05, 0.05, 0.05),     # v testech nečekáme 1 s / 10 s / 1 min / 5 min
        webhook_timeout=1.0,
    )
    values.update(overrides)
    return Settings(**values)


@pytest.fixture(scope="session")
def template_db(tmp_path_factory):
    """Databáze se seedem a 4 týdny historie; vyrobí se jednou a každý test dostane kopii."""
    path = str(tmp_path_factory.mktemp("template") / "template.db")
    conn = get_conn(path)
    init_db(conn)
    seed_lots(conn)
    generate_history(conn, weeks=4, seed=1)
    conn.close()
    return path


@pytest.fixture
def db_path(tmp_path, template_db):
    path = tmp_path / "test.db"
    shutil.copy(template_db, path)
    return str(path)


@pytest.fixture
def client(db_path):
    with TestClient(create_app(make_settings(db_path))) as c:
        yield c


class Receiver:
    """Malý HTTP server, který hraje odběratele webhooků a zapamatuje si, co dostal."""

    def __init__(self):
        self.requests: list[dict] = []
        self.statuses: list[int] = []        # postupně se odpovídá těmito kódy; po vyčerpání platí default
        self.default_status = 200
        self.delay = 0.0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                time.sleep(outer.delay)
                status = outer.statuses.pop(0) if outer.statuses else outer.default_status
                self.send_response(status)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/hooks/parkdata"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def events(self, name: str | None = None) -> list[dict]:
        parsed = [json.loads(r["body"]) for r in self.requests]
        return [p for p in parsed if name is None or p["event"] == name]

    def wait_for(self, predicate, timeout: float = 5.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if predicate():
                return True
            time.sleep(0.02)
        return False

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def receiver():
    r = Receiver()
    yield r
    r.close()
