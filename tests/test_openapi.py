"""openapi.yaml v repozitáři musí odpovídat tomu, co API opravdu umí."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_openapi_yaml_is_up_to_date(client):
    committed = yaml.safe_load((ROOT / "openapi.yaml").read_text(encoding="utf-8"))
    assert committed == client.app.openapi(), "openapi.yaml je zastaralý, spusť: python -m scripts.export_openapi"


def test_openapi_documents_every_endpoint_and_the_webhook(client):
    spec = client.app.openapi()
    expected = {("get", "/api/v1/lots"), ("get", "/api/v1/lots/{lot_id}"), ("get", "/api/v1/lots/{lot_id}/forecast"),
                ("post", "/api/v1/lots/{lot_id}/events"), ("post", "/api/v1/webhooks"), ("get", "/api/v1/webhooks"),
                ("delete", "/api/v1/webhooks/{sub_id}"), ("get", "/api/v1/webhooks/{sub_id}/deliveries"),
                ("get", "/health")}
    assert expected <= {(m, p) for p, ops in spec["paths"].items() for m in ops}
    assert {"lot.occupancy_changed", "ping"} <= set(spec["webhooks"])
    assert "401" in spec["paths"]["/api/v1/lots/{lot_id}/events"]["post"]["responses"]


def test_swagger_ui_is_served(client):
    assert client.get("/docs").status_code == 200
