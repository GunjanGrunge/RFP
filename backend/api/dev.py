"""Local dev app: uvicorn --factory backend.api.dev:create_dev_app --port 8000

In-memory store seeded with the fictional sample data, mock LLM, index built.
Nothing persists between runs.
"""
from fastapi import FastAPI

from backend.api.app import create_app
from backend.samples.seed import seed_store
from backend.store import InMemoryStore


def create_dev_app() -> FastAPI:
    store = InMemoryStore()
    seed_store(store)
    return create_app(store=store)  # builds the mock service and indexes the seeded RFPs
