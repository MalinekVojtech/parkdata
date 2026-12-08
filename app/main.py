"""Vstup pro spuštění API:  uvicorn app.main:app --port 8000

Vyžaduje .env (viz .env.example) s API klíči a WEBHOOK_SECRET.
"""
import logging

from app.api.main import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")

app = create_app()
