"""Nastavení API (A2) z proměnných prostředí. Vzor je v .env.example.

Tajné hodnoty (API klíče, WEBHOOK_SECRET) se nikdy necommitují – jen .env.example.
"""
import os
from dataclasses import dataclass

try:  # .env se načte, pokud je nainstalovaný python-dotenv (je v requirements.txt)
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

from app.data.db import DB_PATH


class ConfigError(RuntimeError):
    """Chybí nebo je špatně nějaké povinné nastavení."""


@dataclass(frozen=True)
class Settings:
    db_path: str
    api_keys: dict[str, str]                 # API klíč -> jméno klienta ("simulator", "kam-zaparkovat")
    webhook_secret: str                      # sdílený tajný klíč pro HMAC podpis webhooků
    rate_limits: dict[str, int]              # jméno klienta -> požadavků za minutu (vlastní limit)
    default_rate_limit: int = 60             # pro ostatní klienty a pro dotazy bez klíče (podle IP)
    webhook_retry_delays: tuple[float, ...] = (1.0, 10.0, 60.0, 300.0)   # sekundy před 2., 3., 4., 5. pokusem
    webhook_timeout: float = 3.0             # timeout jednoho doručení / pingu (s)

    @classmethod
    def from_env(cls) -> "Settings":
        keys: dict[str, str] = {}
        for env_name, client in (("SIMULATOR_API_KEY", "simulator"), ("B_API_KEY", "kam-zaparkovat")):
            value = os.getenv(env_name, "").strip()
            if value:
                if value in keys:
                    raise ConfigError(f"{env_name} má stejnou hodnotu jako klíč klienta '{keys[value]}'. Klíče musí být různé.")
                keys[value] = client

        secret = os.getenv("WEBHOOK_SECRET", "").strip()
        if not keys:
            raise ConfigError("Chybí API klíče. Zkopíruj .env.example do .env a nastav SIMULATOR_API_KEY a B_API_KEY.")
        if not secret:
            raise ConfigError("Chybí WEBHOOK_SECRET. Zkopíruj .env.example do .env a nastav ho (stejná hodnota u A i B).")

        delays = tuple(float(x) for x in os.getenv("WEBHOOK_RETRY_DELAYS", "1,10,60,300").split(",") if x.strip())
        return cls(
            db_path=os.getenv("PARKDATA_DB") or DB_PATH,
            api_keys=keys,
            webhook_secret=secret,
            rate_limits={"simulator": int(os.getenv("SIMULATOR_RATE_LIMIT_PER_MIN", "600"))},
            default_rate_limit=int(os.getenv("RATE_LIMIT_PER_MIN", "60")),
            webhook_retry_delays=delays,
            webhook_timeout=float(os.getenv("WEBHOOK_TIMEOUT", "3")),
        )
