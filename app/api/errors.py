"""Jednotný formát chyb { error: { code, message, details } } pro celé API (A2)."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.services.errors import DomainError

log = logging.getLogger("parkdata.api")


class ApiError(DomainError):
    """Chyba na úrovni API (klíč, limit); navíc může mít vlastní hlavičky, třeba Retry-After."""

    def __init__(self, code: str, message: str, http_status: int, details: dict | None = None,
                 headers: dict[str, str] | None = None):
        super().__init__(code, message, http_status, details)
        self.headers = headers or {}


def error_response(code: str, message: str, status: int, details: dict | None = None,
                   headers: dict[str, str] | None = None) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "details": details or {}}}
    return JSONResponse(body, status_code=status, headers=headers)


_HTTP_ERRORS = {
    404: ("NOT_FOUND", "Adresa neexistuje."),
    405: ("METHOD_NOT_ALLOWED", "Tato metoda není u této adresy povolená."),
}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_error(_: Request, exc: DomainError):
        return error_response(exc.code, exc.message, exc.http_status, exc.details, getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        errors = exc.errors()
        if any(e["type"] == "json_invalid" for e in errors):
            return error_response("INVALID_JSON", "Tělo požadavku není platný JSON.", 400)
        items = []
        for e in errors:
            where, *path = e["loc"]
            items.append({"in": where, "field": ".".join(str(p) for p in path), "message": e["msg"]})
        first = items[0]
        code = "INVALID_BODY" if first["in"] == "body" else "INVALID_PARAMETER"
        field = first["field"] or "(tělo požadavku)"
        return error_response(code, f"Neplatný vstup '{field}': {first['message']}", 422, {"errors": items})

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException):
        code, message = _HTTP_ERRORS.get(exc.status_code, (f"HTTP_{exc.status_code}", str(exc.detail)))
        return error_response(code, message, exc.status_code, headers=getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        log.exception("Neočekávaná chyba při %s %s", request.method, request.url.path)
        return error_response("INTERNAL_ERROR", "Na serveru nastala neočekávaná chyba.", 500)
