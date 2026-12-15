"""FastAPI entrypoint.

Intentionally minimal for now — this is the first commit of the rebuilt
layered structure (see CLAUDE.md / ARCHITECTURE for the rebuild rationale).
Domain routers (alerts, whitelist, auth, ingest, predict) get added here as
each is rebuilt in domain/ and ml/, not resurrected wholesale from the old
codebase.
"""

from __future__ import annotations

from fastapi import FastAPI

from vigilia.api.middleware import SecurityHeadersMiddleware
from vigilia.api.v1.routers.alerts import router as alerts_router
from vigilia.api.v1.routers.analytics import router as analytics_router
from vigilia.api.v1.routers.audit import router as audit_router
from vigilia.api.v1.routers.auth import router as auth_router
from vigilia.api.v1.routers.governance import router as governance_router
from vigilia.api.v1.routers.graph import router as graph_router
from vigilia.api.v1.routers.ingest import router as ingest_router
from vigilia.api.v1.routers.investigators import router as investigators_router
from vigilia.api.v1.routers.ledger import router as ledger_router
from vigilia.shared.logging import get_logger

logger = get_logger(__name__)

app = FastAPI(title="Vigilia")
app.add_middleware(SecurityHeadersMiddleware)
app.include_router(ingest_router)
app.include_router(graph_router)
app.include_router(ledger_router)
app.include_router(analytics_router)
app.include_router(auth_router)
app.include_router(audit_router)
app.include_router(alerts_router)
app.include_router(governance_router)
app.include_router(investigators_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
