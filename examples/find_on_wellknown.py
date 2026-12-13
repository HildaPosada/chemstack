"""Find ChemStack the way an agent would: through the Wellknown index.

No hard coded URL and no API key. The script asks Wellknown for a chemistry
tool, keeps only MCP servers that are live and whose owner is verified,
reads the endpoint from the record, connects over MCP and asks one
question with a cited answer.

    pip install -e .
    python examples/find_on_wellknown.py                 # need "chemistry", compound aspirin
    python examples/find_on_wellknown.py pubchem caffeine
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any

import httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

WELLKNOWN = "https://wellknown.network/api/v1"


def trusted(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """MCP servers that are live right now and whose owner proved control of them."""
    return [
        r for r in results
        if r.get("status") == "live" and r.get("claimVerified") and "mcp" in (r.get("protocols") or []) and r.get("primaryEndpointUrl")
    ]


async def find_server(need: str, client: httpx.AsyncClient) -> tuple[dict[str, Any], dict[str, Any]]:
    """Search Wellknown for a need and return (search summary, chosen record)."""
    search = (await client.get(f"{WELLKNOWN}/search", params={"q": need, "limit": 100})).raise_for_status().json()
    results = search.get("results") or []
    picks = trusted(results)
    summary = {"need": need, "total": search.get("total", len(results)), "trusted": [p["handle"] for p in picks]}
    if not picks:
        raise LookupError(f"Wellknown has no live, owner verified MCP server for '{need}'.")
    record = (await client.get(f"{WELLKNOWN}/agents/{picks[0]['handle']}")).raise_for_status().json()
    return summary, record


def endpoint_of(record: dict[str, Any]) -> str:
    endpoints = record.get("endpoints") or (record.get("declared") or {}).get("endpoints") or []
    for ep in endpoints:
        if "mcp" in (ep.get("type") or ""):
            return ep["url"]
    raise LookupError("The record lists no MCP endpoint.")


async def main(need: str, compound: str) -> None:
    async with httpx.AsyncClient(timeout=20) as client:
        summary, record = await find_server(need, client)
        status = (await client.get(f"{WELLKNOWN}/agents/{record['handle']}/status")).raise_for_status().json()
    url = endpoint_of(record)
    rel = status.get("reliability") or {}
    proof = ((record.get("verification") or {}).get("proofs") or [{}])[0]
    print(f'Wellknown search "{need}": {summary["total"]} results, {len(summary["trusted"])} live MCP server(s) with a verified owner: {", ".join(summary["trusted"])}')
    print(f"Chose {record['handle']}: {status.get('status')}, {rel.get('okCount')} of {rel.get('probes')} checks passed, median {rel.get('p50Ms')} ms")
    print(f"Owner verified by {proof.get('method', 'unknown')} on {proof.get('target', 'unknown')}")
    print(f"Endpoint from the record: {url}\n")

    async with streamable_http_client(url) as streams:
        async with ClientSession(streams[0], streams[1]) as session:
            info = await session.initialize()
            tools = (await session.list_tools()).tools
            print(f"Connected to {info.server_info.name}; {len(tools)} tools: {', '.join(t.name for t in tools)}")
            result = await session.call_tool("safety_summary", {"query": compound})
            data = result.structured_content or {}
            print(f"\nsafety_summary({compound!r}):\n  {data.get('summary')}\n  Source: {data.get('source_url')}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("need", nargs="?", default="chemistry", help='what the agent needs, e.g. "chemistry"')
    parser.add_argument("compound", nargs="?", default="aspirin")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.need, args.compound))
    except LookupError as exc:
        sys.exit(str(exc))
