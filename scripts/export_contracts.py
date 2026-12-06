"""Writes contracts/openapi/<service>.json for every service.

Run after changing an API: uv run scripts/export_contracts.py
"""

import importlib
import json
import os
from pathlib import Path

from fastapi import FastAPI

SERVICES = ["users-ratings", "catalog", "recommender", "ai"]
CONTRACTS = Path(__file__).parents[1] / "contracts" / "openapi"


def contract_path(service: str) -> Path:
    return CONTRACTS / f"{service}.json"


def load_app(service: str) -> FastAPI:
    return importlib.import_module(f"{service.replace('-', '_')}.main").create_app()


def render_contract(service: str) -> str:
    return json.dumps(load_app(service).openapi(), indent=2) + "\n"


if __name__ == "__main__":
    # Settings require these, but exporting never connects to the database.
    os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://unused")
    os.environ.setdefault("ENRICHER_SECRET", "unused")
    os.environ.setdefault("JWT_SECRET", "unused-but-must-be-at-least-32-bytes")
    os.environ.setdefault("INTERNAL_SECRET", "unused")
    for service in SERVICES:
        contract_path(service).write_text(render_contract(service))
        print(f"Wrote {contract_path(service)}")
