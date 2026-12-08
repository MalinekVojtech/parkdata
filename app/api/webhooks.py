"""Endpointy /webhooks (A2): registrace odběratelů a historie doručení. Všechny vyžadují X-API-Key."""
from fastapi import APIRouter, Depends, Path, Query, Response

from app.api.deps import Client, get_db, get_webhooks, require_key
from app.api.schemas import DeliveryPage, WebhookIn, WebhookOut, error_responses
from app.services import webhooks as webhook_service
from app.services.webhooks import WebhookManager

router = APIRouter(prefix="/webhooks", tags=["Webhooky"], dependencies=[Depends(require_key)])

SubId = Path(pattern=r"^sub-\d+$", description="Id odběratele.", examples=["sub-12"])


@router.post("", response_model=WebhookOut, status_code=201, summary="Registrace odběratele",
             responses={200: {"model": WebhookOut, "description": "Adresa už byla zaregistrovaná; odběratel se znovu aktivoval."},
                        **error_responses(400, 401, 422, 429)})
def register_webhook(body: WebhookIn, response: Response, webhooks: WebhookManager = Depends(get_webhooks)):
    """Přihlásí adresu k odběru `lot.occupancy_changed`.

    API nejdřív pošle na adresu podepsaný `ping`; musí odpovědět **2xx**, jinak se registrace odmítne
    (`WEBHOOK_UNREACHABLE`). Stejná adresa podruhé nevytvoří duplicitu: vrátí stejné `id` (200)
    a odběratele znovu aktivuje, pokud byl `inactive`. Popis zpráv a podpisu: `docs/webhooks.md`.
    """
    webhook, created = webhooks.register(body.url)
    if not created:
        response.status_code = 200
    return webhook


@router.get("", response_model=list[WebhookOut], summary="Seznam odběratelů", responses=error_responses(401, 429))
def get_webhooks_list(conn=Depends(get_db)):
    return webhook_service.list_webhooks(conn)


@router.delete("/{sub_id}", status_code=204, summary="Odhlášení odběratele",
               responses=error_responses(401, 404, 429))
def delete_webhook(sub_id: str = SubId, conn=Depends(get_db)):
    webhook_service.delete_webhook(conn, sub_id)
    return Response(status_code=204)


@router.get("/{sub_id}/deliveries", response_model=DeliveryPage, summary="Historie doručení",
            responses=error_responses(401, 404, 422, 429))
def get_deliveries(sub_id: str = SubId, page: int = Query(1, ge=1), pageSize: int = Query(20, ge=1, le=100),
                   conn=Depends(get_db)):
    """Stav každého doručení: počet pokusů, poslední HTTP status a chyba. Nejnovější první."""
    return webhook_service.list_deliveries(conn, sub_id, page, pageSize)
