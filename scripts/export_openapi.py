"""Vyexportuje OpenAPI popis API do openapi.yaml (A2).

Spuštění:  python -m scripts.export_openapi
Po každé změně endpointů nebo schémat ho spusť znovu (test v tests/test_openapi.py hlídá, že je aktuální).
"""
import tempfile
from pathlib import Path

import yaml

from app.api.main import create_app
from app.config import Settings


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(Settings(db_path=str(Path(tmp) / "export.db"), api_keys={}, webhook_secret="x", rate_limits={}))
        spec = app.openapi()
    target = Path(__file__).resolve().parents[1] / "openapi.yaml"
    target.write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False, width=100), encoding="utf-8")
    print(f"Zapsáno: {target}")


if __name__ == "__main__":
    main()
