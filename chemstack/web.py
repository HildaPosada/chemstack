"""One web app for the hosted demo: a page for people and an MCP endpoint for agents.

    /              demo page (try every tool in the browser)
    /api/...       small JSON endpoints the page calls
    /mcp           ChemStack MCP server over streamable HTTP (connect any MCP client)
    /healthz       health check

Run locally:  uvicorn chemstack.web:app --port 8000
On Vercel, app.py at the repo root exposes this same `app`.
"""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
from mcp.server.transport_security import TransportSecuritySettings

from . import server
from .sandcovery import get_runner

PAGE = Path(__file__).parent / "static" / "index.html"
# Public proof for the Wellknown index that this deployment belongs to the ChemStack record.
WELLKNOWN_PROOF = Path(__file__).parent / "static" / "wellknown-verify.txt"


class AnalysisRequest(BaseModel):
    molecules: list[str] = Field(default_factory=list)
    analysis: str = "similarity"
    pattern: str | None = None


def _public_hosts() -> list[str]:
    hosts = []
    for var in ("CHEMSTACK_PUBLIC_HOST", "VERCEL_PROJECT_PRODUCTION_URL", "VERCEL_URL", "VERCEL_BRANCH_URL", "SPACE_HOST"):
        value = os.environ.get(var, "").strip()
        if value:
            hosts.append(value.replace("https://", "").replace("http://", "").rstrip("/"))
    return hosts


def _transport_security() -> TransportSecuritySettings:
    """Allow the deployment's own host names; still block DNS rebinding from anywhere else."""
    hosts = ["localhost:*", "127.0.0.1:*", *_public_hosts()]
    origins = ["http://localhost:*", "http://127.0.0.1:*", *[f"https://{h}" for h in _public_hosts()]]
    return TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins)


def create_app() -> FastAPI:
    mcp_app = server.mcp.streamable_http_app(
        stateless_http=True,
        json_response=True,
        host="0.0.0.0",
        transport_security=_transport_security(),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if os.environ.get("CHEMSTACK_PREWARM") == "1" and os.environ.get("SANDCOVERY_API_KEY"):
            asyncio.get_running_loop().create_task(get_runner().ensure_sandbox())
        async with mcp_app.router.lifespan_context(app):
            yield
        await get_runner().shutdown()

    app = FastAPI(title="ChemStack", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/", response_class=HTMLResponse)
    async def page() -> str:
        return PAGE.read_text(encoding="utf-8")

    @app.get("/.well-known/wellknown-verify.txt", response_class=PlainTextResponse)
    async def wellknown_verify() -> str:
        return WELLKNOWN_PROOF.read_text(encoding="utf-8") if WELLKNOWN_PROOF.is_file() else ""

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        return {
            "ok": True,
            "tools": [t.name for t in await server.mcp.list_tools()],
            "mcp": "/mcp",
            "sandbox_configured": bool(os.environ.get("SANDCOVERY_API_KEY")),
            "ncbi_key_configured": bool(os.environ.get("NCBI_API_KEY")),
        }

    @app.get("/api/compound")
    async def compound(q: str) -> dict[str, Any]:
        lookup = await server.compound_lookup(q)
        if not lookup.get("found"):
            return {"lookup": lookup}
        cid = str(lookup["cid"])
        props, safety = await asyncio.gather(server.compound_properties(cid), server.safety_summary(cid))
        return {"lookup": lookup, "properties": props, "safety": safety}

    @app.get("/api/biology")
    async def biology(q: str, organism: str = "human") -> dict[str, Any]:
        protein, gene = await asyncio.gather(server.protein_lookup(q, organism), server.gene_search(q, organism))
        return {"protein": protein, "gene": gene}

    @app.post("/api/analysis")
    async def analysis(body: AnalysisRequest) -> dict[str, Any]:
        if body.analysis not in ("similarity", "substructure", "descriptors", "draw"):
            return {"found": False, "message": "Unknown analysis."}
        return await server.run_chem_analysis(body.molecules, body.analysis, body.pattern)  # type: ignore[arg-type]

    @app.post("/api/warm")
    async def warm() -> dict[str, Any]:
        try:
            cold = await get_runner().ensure_sandbox()
        except Exception as exc:
            return {"ok": False, "message": str(exc)}
        sb = get_runner().sandbox or {}
        return {"ok": True, "cold_start": cold, "sandbox_id": sb.get("id"), "provider": sb.get("provider"),
                "setup_seconds": get_runner().setup_seconds if cold else 0}

    @app.exception_handler(Exception)
    async def on_error(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=500, content={"found": False, "message": "Something went wrong on the server. Please try again."})

    # MCP's own route, served at exactly /mcp.
    for route in mcp_app.routes:
        app.router.routes.append(route)
    return app


app = create_app()
