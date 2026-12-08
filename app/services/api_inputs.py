"""Ověření vstupů, které nejde popsat jen typem (A2): near=lat,lon a čas předpovědi."""
from datetime import datetime, timedelta

from app.services.errors import DomainError
from app.services.timeutils import parse_utc, utcnow

MAX_FORECAST_AHEAD = timedelta(hours=24)
MAX_FORECAST_PAST = timedelta(minutes=5)      # malá tolerance kvůli nepřesným hodinám klienta


def invalid_param(param: str, message: str, **details) -> DomainError:
    return DomainError("INVALID_PARAMETER", message, 422, {"param": param, **details})


def parse_near(text: str) -> tuple[float, float]:
    """'50.08,14.42' -> (lat, lon). lat −90 až 90, lon −180 až 180."""
    try:
        lat_text, lon_text = text.split(",")
        lat, lon = float(lat_text), float(lon_text)
    except ValueError:
        raise invalid_param("near", "near musí mít tvar lat,lon, např. 50.08,14.42.")
    if not -90 <= lat <= 90:
        raise invalid_param("near", "Zeměpisná šířka (lat) musí být v rozmezí −90 až 90.", lat=lat)
    if not -180 <= lon <= 180:
        raise invalid_param("near", "Zeměpisná délka (lon) musí být v rozmezí −180 až 180.", lon=lon)
    return lat, lon


def parse_forecast_time(text: str | None, now: datetime | None = None) -> datetime:
    """Čas předpovědi: ISO 8601 se zónou (např. ...Z), nejvýš 24 h dopředu. Bez hodnoty = teď."""
    now = now or utcnow()
    if text is None:
        return now
    try:
        at = parse_utc(text)
    except (ValueError, AttributeError):
        raise invalid_param("at", "at musí být čas ve formátu ISO 8601 se zónou, např. 2026-12-01T08:15:00Z.")
    if at > now + MAX_FORECAST_AHEAD:
        raise invalid_param("at", "Předpověď jde vyžádat nejvýš 24 hodin dopředu.")
    if at < now - MAX_FORECAST_PAST:
        raise invalid_param("at", "Čas předpovědi nesmí být v minulosti.")
    return at
