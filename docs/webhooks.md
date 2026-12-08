# Webhooky ParkData → Kam zaparkovat

ParkData posílá odběratelům zprávu, kdykoli se změní obsazenost nějakého parkoviště.
Odběratel (B) se zaregistruje přes `POST /api/v1/webhooks` a na zadané adrese přijímá `POST` požadavky.

## Registrace

```http
POST /api/v1/webhooks
X-API-Key: <klíč B>
Content-Type: application/json

{ "url": "http://localhost:9000/hooks/parkdata" }
```

1. ParkData pošle na `url` podepsaný **ping** (viz níže). Adresa musí odpovědět **2xx**,
   jinak registrace skončí chybou `422 WEBHOOK_UNREACHABLE` a nic se neuloží.
   Odběratel proto musí být už spuštěný a poslouchat, když se registruje (B při startu opakuje, dokud A nenaběhne).
2. Odpověď `201` obsahuje `id` (např. `sub-12`) a `status: "active"`.
3. **Stejná adresa podruhé** nevytvoří duplicitu: vrátí `200` se stejným `id` a odběratele znovu aktivuje
   (hodí se, když se B restartuje, nebo když byl odběratel `inactive`).

Další endpointy: `GET /api/v1/webhooks` (seznam), `DELETE /api/v1/webhooks/{id}` (odhlášení, `204`),
`GET /api/v1/webhooks/{id}/deliveries` (historie doručení: stav, počet pokusů, poslední HTTP status a chyba).

## Zprávy

Každá zpráva je `POST` s hlavičkami:

| Hlavička | Význam |
|---|---|
| `Content-Type: application/json` | tělo je JSON |
| `X-Signature: sha256=<hex>` | HMAC-SHA256 těla se sdíleným tajným klíčem `WEBHOOK_SECRET` |
| `X-Event-Id` | unikátní id zprávy, **při opakování stejné**; podle něj zahazuj duplicity |

### `lot.occupancy_changed`

```json
{ "event": "lot.occupancy_changed", "lotId": "palladium", "occupied": 187, "capacity": 200, "freeSpots": 13, "timestamp": "2026-12-01T08:14:05Z" }
```

Posílá se jen tehdy, když událost obsazenost opravdu změnila (opakovaná událost se stejným `eventId`
nebo `snapshot` se stejným číslem webhook nevyvolá). `X-Event-Id` je `parkdata-<eventId původní události>`.
`timestamp` je čas události, která změnu způsobila (UTC).

### `ping`

```json
{ "event": "ping", "subscriptionId": "sub-12", "timestamp": "2026-12-01T08:14:05Z" }
```

Posílá se jen při registraci, `X-Event-Id` je `ping-<uuid>`. Stačí odpovědět `200`.

## Co má odběratel udělat

1. Přečíst **surové tělo** požadavku (bajty) a ověřit podpis. Podepisuje se přesně to, co přišlo po drátě,
   proto tělo před ověřením nerozparsuj a znovu neserializuj.
2. Zahodit zprávu, jejíž `X-Event-Id` už zpracoval (ale i tak odpovědět `200`).
3. Odpovědět rychle kódem **2xx**; zpracování ať se děje až potom.

### Ověření podpisu (Python)

```python
import hashlib
import hmac


def verify_signature(secret: str, raw_body: bytes, header: str | None) -> bool:
    expected = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header or "")
```

Ve FastAPI vezmi tělo z `await request.body()` (ne z parsovaného modelu):

```python
@app.post("/hooks/parkdata")
async def parkdata_hook(request: Request):
    raw = await request.body()
    if not verify_signature(SECRET, raw, request.headers.get("X-Signature")):
        raise HTTPException(401, "Neplatný podpis")
    event_id = request.headers["X-Event-Id"]
    if event_id in seen:          # už zpracováno
        return {"ok": True}
    seen.add(event_id)
    message = json.loads(raw)
    ...
    return {"ok": True}
```

### Ověření podpisu (Node.js)

```js
const crypto = require("crypto");

function verifySignature(secret, rawBody, header) {
  const expected = "sha256=" + crypto.createHmac("sha256", secret).update(rawBody).digest("hex");
  const a = Buffer.from(expected);
  const b = Buffer.from(header || "");
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}
```

V Expressu potřebuješ surové tělo: `app.use(express.json({ verify: (req, _res, buf) => { req.rawBody = buf; } }))`
a pak `verifySignature(SECRET, req.rawBody, req.get("X-Signature"))`.

## Když doručení selže

Za selhání se považuje jakákoli odpověď mimo 2xx, chyba spojení i timeout (výchozí 3 s).

| Pokus | Kdy |
|---|---|
| 1 | hned |
| 2 | 1 s po selhání prvního |
| 3 | 10 s po selhání druhého |
| 4 | 1 min po selhání třetího |
| 5 | 5 min po selhání čtvrtého |

Selže-li i pátý pokus, doručení má stav `failed` a odběratel se označí `inactive` (nové zprávy nedostává).
Znovu ho aktivuje opakovaná registrace stejné adresy. Nedoručené zprávy zůstávají v databázi,
takže se po restartu API doručování obnoví.

Zprávy nemají zaručené pořadí (opakování může doručit starší zprávu po novější). Odběratel proto
u každého parkoviště porovnává `timestamp` a starší zprávu, než kterou už použil, ignoruje.
Při výpadku webhooků může B kdykoli zjistit aktuální stav přes `GET /api/v1/lots`.
