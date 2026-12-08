# ParkData

Evidence parkovišť a předpověď obsazenosti. Je to jedna ze dvou aplikací projektu Parkování
(druhá je *Kam zaparkovat*, ta přes ParkData API zjišťuje, kde je volno).

* **REST API** – seznam a detail parkovišť, předpověď obsazenosti, příjem událostí (příjezd, odjezd, snapshot)
* **Webhooky** – ParkData sama oznámí odběrateli změnu obsazenosti
* **Simulátor** – vygeneruje historii a živý provoz, ať je na prezentaci co ukázat

* Kontrakt s druhou aplikací: [docs/kontrakt.md](docs/kontrakt.md)

## Spuštění

```bash
pip install -r requirements.txt
cp .env.example .env          # a v .env změň API klíče a WEBHOOK_SECRET
python -m scripts.reset_data  # databáze se seedem a 4 týdny historie
uvicorn app.main:app --port 8000
```

* Interaktivní dokumentace (Swagger UI): <http://localhost:8000/docs>
* Kontrola běhu: `GET http://localhost:8000/health` → `{"status":"ok"}`
* Simulátor přes API: `python -m simulator.live --mode api --api-key <SIMULATOR_API_KEY>`
  (scénář, který zaplní parkoviště: `--scenario fill --lot palladium`)
* Testy: `pytest`

Konfigurace je v proměnných prostředí (`.env`, vzor v `.env.example`):

| Proměnná | K čemu |
|---|---|
| `SIMULATOR_API_KEY`, `B_API_KEY` | API klíče simulátoru a aplikace Kam zaparkovat (posílají se v `X-API-Key`) |
| `WEBHOOK_SECRET` | sdílený tajný klíč pro podpis webhooků (stejná hodnota u B) |
| `PARKDATA_DB` | cesta k SQLite databázi |
| `RATE_LIMIT_PER_MIN` | limit požadavků za minutu na klíč / na IP bez klíče (60); simulátor má vlastní `SIMULATOR_RATE_LIMIT_PER_MIN` (600) |
| `WEBHOOK_RETRY_DELAYS`, `WEBHOOK_TIMEOUT` | pauzy mezi pokusy o doručení (`1,10,60,300`) a timeout (3 s) |

## API

Úplný popis je v [`openapi.yaml`](openapi.yaml) (a živě na `/docs`). Všechny endpointy jsou pod `/api/v1`.

| Endpoint | K čemu | Klíč |
|---|---|---|
| `GET /lots?near=lat,lon&radius=m&sort=distance\|free\|name&page=&pageSize=` | seznam parkovišť (filtr, řazení, stránkování) | ne |
| `GET /lots/{id}` | detail s aktuální obsazeností | ne |
| `GET /lots/{id}/forecast?at=<ISO čas>` | předpověď obsazenosti (nejvýš 24 h dopředu) | ne |
| `POST /lots/{id}/events` | příjem události od simulátoru nebo od B | **ano** |
| `POST /webhooks`, `GET /webhooks`, `DELETE /webhooks/{id}` | registrace a správa odběratelů | **ano** |
| `GET /webhooks/{id}/deliveries` | historie doručení webhooků | **ano** |
| `GET /health` (bez `/api/v1`) | kontrola běhu | ne |

Pravidla, která platí všude:

* Všechny časy jsou UTC v ISO 8601 se `Z`.
* Chyby mají vždy tvar `{ "error": { "code", "message", "details" } }` s kódem `400`, `401`, `404`, `409`, `422` nebo `429`.
  Seznam kódů je v `openapi.yaml` u jednotlivých endpointů.
* Po překročení limitu přijde `429` a hlavička `Retry-After` (sekundy). Každá odpověď nese `X-RateLimit-Limit` a `X-RateLimit-Remaining`.
* `POST /lots/{id}/events` vrací při úspěchu vždy `200`, i u opakovaného `eventId` (stejná odpověď jako poprvé).
* Vrstvy kódu: `app/api/` (routery, žádná logika) → `app/services/` (logika) → `app/data/` (databáze).

## Webhooky

Při změně obsazenosti pošle ParkData zprávu `lot.occupancy_changed` všem aktivním odběratelům,
podepsanou hlavičkou `X-Signature` (HMAC-SHA256). Odběratel se registruje přes `POST /webhooks`,
adresa se ověří podepsaným pingem. Selhání se opakuje po 1 s, 10 s, 1 min a 5 min, potom je odběratel `inactive`.
Popis zpráv, ukázky ověření podpisu v Pythonu a Node.js a pravidla opakování jsou v [`docs/webhooks.md`](docs/webhooks.md).

## Kontrakt s aplikací Kam zaparkovat

Kontrakt rozhraní schválený všemi čtyřmi (zkopírovaný i v dokumentaci druhého repozitáře) se mění jen po dohodě.
Co z něj A2 splňuje:

* B → A: `GET /api/v1/lots`, `GET /api/v1/lots/{id}/forecast`, `POST /api/v1/lots/{id}/events`, `POST /api/v1/webhooks` (hlavička `X-API-Key`)
* A → B: `POST /hooks/parkdata` s `lot.occupancy_changed`, hlavičkami `X-Signature` a `X-Event-Id`; při registraci podepsaný `ping`
* `GET /health` → `{"status":"ok"}`
* Chyby ve společném formátu; chybějící historie = `lowConfidence: true` u předpovědi
* Při výpadku B se doručení opakuje; při výpadku A použije B poslední data (`stale`) a vrátí se k nim přes `GET /lots`

Předpověď (vzorec, τ = 30 min, příklad): [`docs/predpoved.md`](docs/predpoved.md).
