"""Offline test of the Wellknown discovery example with recorded API shapes."""

import asyncio
import importlib.util
from pathlib import Path

import httpx

spec = importlib.util.spec_from_file_location("find_on_wellknown", Path(__file__).resolve().parents[1] / "examples" / "find_on_wellknown.py")
fw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fw)

# Trimmed from a real search for "chemistry" on Dec 12, 2026: 64 results, only ChemStack verified.
SEARCH = {"query": "chemistry", "total": 64, "results": [
    {"handle": "chemistry", "protocols": ["mcp"], "status": "live", "claimVerified": False, "primaryEndpointUrl": "https://mcp.covasyn.com/mcp"},
    {"handle": "stem-calc-chemistry", "protocols": ["a2a"], "status": "live", "claimVerified": False, "primaryEndpointUrl": "https://chemcalc.star365.site"},
    {"handle": "chemstack", "protocols": ["mcp"], "status": "live", "claimVerified": True, "primaryEndpointUrl": "https://chemstack.vercel.app/mcp"},
    {"handle": "offline-verified", "protocols": ["mcp"], "status": "down", "claimVerified": True, "primaryEndpointUrl": "https://example.org/mcp"},
]}
RECORD = {"handle": "chemstack", "declared": {"endpoints": [{"url": "https://chemstack.vercel.app/mcp", "type": "mcp_streamable_http"}]},
          "verification": {"claimed": True, "proofs": [{"method": "well_known_file", "target": "chemstack.vercel.app"}]}}


def handler(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/search"):
        return httpx.Response(200, json=SEARCH)
    if request.url.path.endswith("/agents/chemstack"):
        return httpx.Response(200, json=RECORD)
    return httpx.Response(404, json={})


def test_only_live_verified_mcp_servers_are_trusted():
    assert [r["handle"] for r in fw.trusted(SEARCH["results"])] == ["chemstack"]


def test_find_server_reads_endpoint_from_record():
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await fw.find_server("chemistry", client)
    summary, record = asyncio.run(go())
    assert summary == {"need": "chemistry", "total": 64, "trusted": ["chemstack"]}
    assert fw.endpoint_of(record) == "https://chemstack.vercel.app/mcp"


def test_no_trusted_server_raises():
    async def go():
        empty = httpx.MockTransport(lambda r: httpx.Response(200, json={"total": 3, "results": SEARCH["results"][:2]}))
        async with httpx.AsyncClient(transport=empty) as client:
            await fw.find_server("chemistry", client)
    try:
        asyncio.run(go())
    except LookupError:
        return
    raise AssertionError("expected LookupError")
