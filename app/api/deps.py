"""Závislosti endpointů (A2): databáze, identifikace klienta podle API klíče, limit požadavků."""
import hmac
from dataclasses import dataclass

from fastapi import Depends, Request, Response, Security
from fastapi.security import APIKeyHeader

from app.api.errors import ApiError
from app.config import Settings
from app.data.db import get_conn
from app.services.webhooks import WebhookManager

api_key_scheme = APIKeyHeader(name="X-API-Key", auto_error=False, description="API klíč (povinný pro zápis).")


@dataclass(frozen=True)
class Client:
    name: str | None      # jméno podle klíče; None = anonymní čtení bez klíče


def get_db(request: Request):
    conn = get_conn(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_webhooks(request: Request) -> WebhookManager:
    return request.app.state.webhooks


def _client_for_key(settings: Settings, key: str) -> str | None:
    found = None
    for known, name in settings.api_keys.items():       # bez předčasného konce, ať se nedá měřit čas
        if hmac.compare_digest(known.encode(), key.encode()):
            found = name
    return found


def identify_client(request: Request, response: Response) -> Client:
    """Pro každý požadavek: pozná klienta, ohlídá limit a nastaví hlavičky X-RateLimit-*.

    Hlavička X-API-Key se zkontroluje vždy, když je poslaná (špatný klíč = 401 i při čtení).
    Dotazy bez klíče se počítají podle IP adresy.
    """
    settings: Settings = request.app.state.settings
    key = request.headers.get("X-API-Key")
    name = None
    if key is not None:
        name = _client_for_key(settings, key)
        if name is None:
            raise ApiError("INVALID_API_KEY", "Neplatný API klíč v hlavičce X-API-Key.", 401)

    identity = name or f"ip:{request.client.host if request.client else 'unknown'}"
    limit = settings.rate_limits.get(name, settings.default_rate_limit) if name else settings.default_rate_limit
    allowed, remaining, retry_after = request.app.state.limiter.hit(identity, limit)
    if not allowed:
        raise ApiError("RATE_LIMITED", f"Překročen limit {limit} požadavků za minutu.", 429,
                       {"limit": limit, "retryAfterSeconds": retry_after},
                       {"Retry-After": str(retry_after), "X-RateLimit-Limit": str(limit), "X-RateLimit-Remaining": "0"})
    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(remaining)
    request.state.client_name = identity
    return Client(name)


def require_key(client: Client = Depends(identify_client), _scheme: str | None = Security(api_key_scheme)) -> Client:
    """Pro zápis a správu odběratelů: bez platného klíče 401."""
    if client.name is None:
        raise ApiError("MISSING_API_KEY", "Tento endpoint vyžaduje hlavičku X-API-Key.", 401)
    return client
