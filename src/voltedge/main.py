"""Indgang til API'et.

Endpoints skal være TYNDE: de oversætter HTTP til kald i applikations-/domænelaget.
Forretningsregler må ikke skrives her.
"""
import logging

from fastapi import FastAPI

from voltedge.monitoring.api import router as monitoring_router

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="VoltEdge EV MVP")
app.include_router(monitoring_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
