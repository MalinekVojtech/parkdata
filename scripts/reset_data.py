"""Reset databáze do známého stavu: smaže vše, naplní parkoviště a historii.

Spuštění:  python -m scripts.reset_data --weeks 4 --seed 42
"""
import argparse

from app.data.db import DB_PATH, get_conn, reset_db
from app.data.seed_data import seed_lots
from simulator.history import generate_history


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset a nové naplnění dat ParkData")
    parser.add_argument("--weeks", type=int, default=4, help="kolik týdnů historie vygenerovat")
    parser.add_argument("--seed", type=int, default=42, help="seed náhody (stejný = stejná data)")
    args = parser.parse_args()

    conn = get_conn()
    reset_db(conn)
    seed_lots(conn)
    count = generate_history(conn, weeks=args.weeks, seed=args.seed)
    print(f"Hotovo: {DB_PATH} – parkoviště naplněna, {count} historických záznamů.")


if __name__ == "__main__":
    main()
