"""Indgang til API'et. Kun et health check er med i skabelonen.

Endpoints skal være TYNDE: de oversætter HTTP til kald i applikations-/domænelaget.
Forretningsregler må ikke skrives her.
"""
from fastapi import FastAPI

app = FastAPI(title="VoltEdge EV MVP")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
