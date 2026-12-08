"""Sestavení aplikace ParkData API (A2)."""
import logging
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, Request

from app.api import lots, webhooks
from app.api.deps import get_db, identify_client
from app.api.errors import install_error_handlers
from app.api.schemas import Health, OccupancyChangedPayload, PingPayload, error_responses
from app.config import Settings
from app.data.db import get_conn, init_db
from app.services.errors import DomainError
from app.services.ratelimit import RateLimiter
from app.services.webhooks import WebhookManager, init_webhook_schema

log = logging.getLogger("parkdata.api")

DESCRIPTION = """
REST API pro evidenci parkovišť a předpověď obsazenosti (část **ParkData**).

* Všechny časy jsou **UTC** ve formátu ISO 8601 se `Z`.
* Čtení je veřejné, **zápis a správa webhooků vyžadují hlavičku `X-API-Key`**.
* Limit požadavků na klíč (u anonymního čtení na IP adresu); po překročení `429` s hlavičkou `Retry-After`.
* Všechny chyby mají tvar `{ "error": { "code", "message", "details" } }`.
* Webhooky: viz sekce *Webhooks* níže a `docs/webhooks.md`.
"""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    conn = get_conn(settings.db_path)
    try:
        init_db(conn)                       # tabulky lots a events od A1 (IF NOT EXISTS)
        init_webhook_schema(conn)           # tabulky webhooks a deliveries
        conn.execute("PRAGMA journal_mode = WAL")   # API, simulátor a doručování píšou současně
    finally:
        conn.close()

    manager = WebhookManager(settings.db_path, settings.webhook_secret, settings.webhook_retry_delays,
                             settings.webhook_timeout)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        manager.start()
        yield
        manager.stop()

    app = FastAPI(
        title="ParkData API", version="1.0.0", description=DESCRIPTION, lifespan=lifespan,
        openapi_tags=[{"name": "Parkoviště", "description": "Seznam, detail, předpověď a příjem událostí."},
                      {"name": "Webhooky", "description": "Registrace odběratelů a historie doručení."},
                      {"name": "Provoz", "description": "Kontrola, že aplikace běží."}],
    )
    app.state.settings = settings
    app.state.limiter = RateLimiter()
    app.state.webhooks = manager
    install_error_handlers(app)

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        started = time.perf_counter()
        response = await call_next(request)
        log.info("%s %s -> %s (%.0f ms) klient=%s", request.method, request.url.path, response.status_code,
                 (time.perf_counter() - started) * 1000, getattr(request.state, "client_name", "-"))
        return response

    api = "/api/v1"
    app.include_router(lots.router, prefix=api, dependencies=[Depends(identify_client)])
    app.include_router(webhooks.router, prefix=api, dependencies=[Depends(identify_client)])

    @app.get("/health", response_model=Health, tags=["Provoz"], summary="Kontrola běhu",
             responses={503: {"description": "Databáze není dostupná (DB_UNAVAILABLE)."}})
    def health(conn=Depends(get_db)):
        """Vrací `{"status": "ok"}`, když aplikace běží a funguje databáze. Bez klíče a bez limitu."""
        try:
            conn.execute("SELECT 1").fetchone()
        except Exception:
            raise DomainError("DB_UNAVAILABLE", "Databáze není dostupná.", 503)
        return {"status": "ok"}

    @app.webhooks.post("lot.occupancy_changed", summary="Změna obsazenosti")
    def occupancy_changed_webhook(
        body: OccupancyChangedPayload,
        x_signature: str = Header(description="`sha256=<HMAC-SHA256(WEBHOOK_SECRET, tělo)>` – viz docs/webhooks.md",
                                  examples=["sha256=9f2c..."]),
        x_event_id: str = Header(description="Unikátní id zprávy; při opakování stejné. Odběratel podle něj duplicity zahazuje.",
                                 examples=["parkdata-b-7f3a9c"]),
    ):
        """ParkData **posílá** tuto zprávu (`POST`) na zaregistrovanou adresu při každé změně obsazenosti.

        Odběratel má odpovědět rychle kódem **2xx**. Jiná odpověď nebo timeout = opakování
        po 1 s, 10 s, 1 min a 5 min; pak je odběratel `inactive`.
        """

    @app.webhooks.post("ping", summary="Testovací ping při registraci")
    def ping_webhook(
        body: PingPayload,
        x_signature: str = Header(description="Stejný podpis jako u ostatních zpráv."),
        x_event_id: str = Header(description="Id pingu (`ping-<uuid>`)."),
    ):
        """Při `POST /webhooks` pošle ParkData na novou adresu podepsaný ping. Bez odpovědi **2xx** se registrace odmítne."""

    return app
