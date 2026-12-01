"""Endpointy /lots (A2). Router jen předává data službám, žádná logika."""
from typing import Literal

from fastapi import APIRouter, Depends, Path, Query

from app.api.deps import Client, get_db, get_webhooks, require_key
from app.api.schemas import EventIn, EventResult, Forecast, Lot, LotPage, error_responses
from app.services.api_inputs import parse_forecast_time, parse_near
from app.services.events import ingest_event
from app.services.forecast import forecast
from app.services.lot_search import DEFAULT_RADIUS_M, search_lots
from app.services.occupancy import get_lot
from app.services.webhooks import WebhookManager

router = APIRouter(prefix="/lots", tags=["Parkoviště"])

LotId = Path(min_length=1, max_length=64, description="Slug parkoviště.", examples=["palladium"])


@router.get("", response_model=LotPage, summary="Seznam parkovišť",
            responses=error_responses(401, 422, 429))
def get_lots(
    near: str | None = Query(None, pattern=r"^-?\d+(\.\d+)?,-?\d+(\.\d+)?$", examples=["50.08,14.42"],
                             description="Bod `lat,lon` (např. cíl cesty). Vrátí jen parkoviště v okolí."),
    radius: int | None = Query(None, ge=1, le=20000, examples=[1500],
                               description=f"Okruh kolem `near` v metrech (1–20 000, výchozí {DEFAULT_RADIUS_M}). Jen s `near`."),
    sort: Literal["distance", "free", "name"] | None = Query(
        None, description="`distance` (jen s `near`, výchozí s `near`), `free` (nejvíc volných míst), `name` (výchozí bez `near`)."),
    page: int = Query(1, ge=1),
    pageSize: int = Query(20, ge=1, le=100),
    conn=Depends(get_db),
):
    """Parkoviště s aktuální obsazeností. Čtení je veřejné; klíč `X-API-Key` je nepovinný (limit se pak počítá podle klíče)."""
    return search_lots(conn, near=parse_near(near) if near else None, radius=radius, sort=sort,
                       page=page, page_size=pageSize)


@router.get("/{lot_id}", response_model=Lot, summary="Detail parkoviště",
            responses=error_responses(401, 404, 429))
def get_lot_detail(lot_id: str = LotId, conn=Depends(get_db)):
    return get_lot(conn, lot_id)


@router.get("/{lot_id}/forecast", response_model=Forecast, summary="Předpověď obsazenosti",
            responses=error_responses(401, 404, 422, 429))
def get_lot_forecast(
    lot_id: str = LotId,
    at: str | None = Query(None, examples=["2026-12-01T08:15:00Z"],
                           description="Čas příjezdu, ISO 8601 se zónou. Nejvýš 24 h dopředu; bez hodnoty = teď."),
    conn=Depends(get_db),
):
    """Předpověď podle historie a aktuálního stavu (vzorec a příklad: `docs/predpoved.md`)."""
    get_lot(conn, lot_id)          # neexistující parkoviště = 404 dřív než kontrola času
    return forecast(conn, lot_id, parse_forecast_time(at))


@router.post("/{lot_id}/events", response_model=EventResult, summary="Příjem události (příjezd, odjezd, snapshot)",
             responses=error_responses(400, 401, 404, 409, 422, 429))
def post_event(body: EventIn, lot_id: str = LotId, conn=Depends(get_db),
               webhooks: WebhookManager = Depends(get_webhooks), client: Client = Depends(require_key)):
    """Zapíše událost a aktualizuje obsazenost. **Vyžaduje `X-API-Key`.**

    Stejné `eventId` podruhé nic nezmění a vrátí stejnou odpověď jako poprvé (vždy 200).
    Změní-li událost obsazenost, odejde odběratelům webhook `lot.occupancy_changed`.
    """
    return ingest_event(conn, webhooks, lot_id, event_id=body.eventId, event_type=body.type,
                        timestamp=body.timestamp, value=body.value, source=body.source or client.name)
