"""Schémata požadavků a odpovědí (A2). Z nich se generuje OpenAPI dokumentace."""
from typing import Literal

from pydantic import BaseModel, Field, StrictInt


class ErrorBody(BaseModel):
    code: str = Field(description="Strojově čitelný kód chyby.", examples=["LOT_NOT_FOUND"])
    message: str = Field(description="Popis chyby pro člověka.", examples=["Parkoviště 'xyz' neexistuje."])
    details: dict = Field(default_factory=dict, description="Doplňující údaje (může být prázdné).")


class ErrorResponse(BaseModel):
    error: ErrorBody


class Health(BaseModel):
    status: Literal["ok"]


# ---- parkoviště ----

class Lot(BaseModel):
    id: str = Field(description="Slug parkoviště, stejný ve všech částech projektu.", examples=["palladium"])
    name: str = Field(examples=["OC Palladium"])
    lat: float = Field(examples=[50.0893])
    lon: float = Field(examples=[14.429])
    capacity: int = Field(examples=[200])
    address: str | None = Field(examples=["náměstí Republiky 1078/1"])
    occupied: int = Field(description="Aktuální počet obsazených míst.", examples=[187])
    freeSpots: int = Field(description="capacity − occupied", examples=[13])


class LotListItem(Lot):
    distanceM: int | None = Field(None, description="Vzdálenost od bodu near v metrech; null, když near chybí.",
                                  examples=[420])


class LotPage(BaseModel):
    items: list[LotListItem]
    page: int
    pageSize: int
    total: int = Field(description="Počet parkovišť po filtrování (ne jen na této stránce).")
    totalPages: int


class ForecastBasis(BaseModel):
    currentOccupied: int
    historicalAverage: float | None = Field(description="Historický průměr pro cílový čas; null = historie chybí.")
    minutesAhead: int
    tauMinutes: int


class Forecast(BaseModel):
    lotId: str
    at: str = Field(description="Čas, pro který platí předpověď (UTC).", examples=["2026-12-01T08:15:00Z"])
    capacity: int
    predictedOccupied: int
    predictedFree: int
    freeProbability: float = Field(description="Pravděpodobnost, že tam bude volné místo (0–1).", examples=[0.93])
    lowConfidence: bool = Field(description="true = chybí historie, předpověď vychází jen z aktuálního stavu.")
    basis: ForecastBasis


# ---- události ----

class EventIn(BaseModel):
    eventId: str = Field(min_length=1, max_length=128, description="Unikátní id události. Stejné id podruhé se ignoruje.",
                         examples=["b-7f3a9c"])
    type: Literal["arrival", "departure", "snapshot"] = Field(
        description="arrival = příjezd, departure = odjezd, snapshot = celkový stav ze senzoru.")
    timestamp: str = Field(description="Čas události, ISO 8601 v UTC se Z.", examples=["2026-12-01T08:14:02Z"])
    value: StrictInt | None = Field(None, ge=0, le=1_000_000,
                                    description="arrival/departure: počet aut (výchozí 1); snapshot: celková obsazenost.")
    source: str | None = Field(None, max_length=64, description="Odesílatel; výchozí je jméno klienta podle API klíče.",
                               examples=["kam-zaparkovat"])


class EventResult(BaseModel):
    eventId: str
    lotId: str
    type: str
    timestamp: str
    occupied: int
    capacity: int
    freeSpots: int
    changed: bool = Field(description="Změnila událost obsazenost? Jen tehdy se posílá webhook.")


# ---- webhooky ----

class WebhookIn(BaseModel):
    url: str = Field(min_length=1, max_length=2048, description="Adresa, na kterou se budou posílat změny (POST).",
                     examples=["http://localhost:9000/hooks/parkdata"])


class WebhookOut(BaseModel):
    id: str = Field(examples=["sub-12"])
    url: str
    status: Literal["active", "inactive"] = Field(description="inactive = poslední doručení definitivně selhalo.")
    createdAt: str


class DeliveryOut(BaseModel):
    id: int
    eventId: str = Field(description="Hodnota hlavičky X-Event-Id.", examples=["parkdata-b-7f3a9c"])
    event: str = Field(examples=["lot.occupancy_changed"])
    status: Literal["pending", "delivered", "failed"]
    attempts: int
    lastStatusCode: int | None
    lastError: str | None
    createdAt: str
    lastAttemptAt: str | None
    nextAttemptAt: str | None


class DeliveryPage(BaseModel):
    items: list[DeliveryOut]
    page: int
    pageSize: int
    total: int
    totalPages: int


class OccupancyChangedPayload(BaseModel):
    event: Literal["lot.occupancy_changed"]
    lotId: str = Field(examples=["palladium"])
    occupied: int = Field(examples=[187])
    capacity: int = Field(examples=[200])
    freeSpots: int = Field(examples=[13])
    timestamp: str = Field(description="Čas události, která obsazenost změnila (UTC).", examples=["2026-12-01T08:14:05Z"])


class PingPayload(BaseModel):
    event: Literal["ping"]
    subscriptionId: str = Field(examples=["sub-12"])
    timestamp: str = Field(examples=["2026-12-01T08:14:05Z"])


def error_responses(*codes: int) -> dict:
    descriptions = {
        400: "Tělo požadavku není platný JSON (INVALID_JSON).",
        401: "Chybí nebo je neplatný API klíč (MISSING_API_KEY, INVALID_API_KEY).",
        404: "Objekt neexistuje (LOT_NOT_FOUND, WEBHOOK_NOT_FOUND).",
        409: "Konflikt (CAPACITY_EXCEEDED, INVALID_EVENT, DUPLICATE_EVENT_ID).",
        422: "Neplatný vstup (INVALID_PARAMETER, INVALID_BODY, INVALID_EVENT, INVALID_URL, WEBHOOK_UNREACHABLE).",
        429: "Překročen limit požadavků (RATE_LIMITED). Hlavička Retry-After říká, za kolik sekund to jde znovu.",
    }
    return {code: {"model": ErrorResponse, "description": descriptions[code]} for code in codes}
