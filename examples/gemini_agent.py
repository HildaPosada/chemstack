"""A Gemini agent that uses ChemStack over MCP.

Shows that ChemStack is not tied to one model: Gemini discovers ChemStack's
tools from the MCP server, decides which to call, and answers with the
sources ChemStack returns.

    pip install -e . google-genai
    export GEMINI_API_KEY=...            # or put it in .env
    python examples/gemini_agent.py
    python examples/gemini_agent.py "Is acetone more hazardous than ethanol? Cite sources."
    python examples/gemini_agent.py --url http://localhost:8000/mcp "..."
    python examples/gemini_agent.py --discover   # find the server through Wellknown first
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google import genai  # noqa: E402
from google.genai import errors, types  # noqa: E402
from mcp.client.session import ClientSession  # noqa: E402
from mcp.client.streamable_http import streamable_http_client  # noqa: E402

from chemstack.env import load_dotenv  # noqa: E402

DEFAULT_URL = "https://chemstack.vercel.app/mcp"
# Newest first; the first one this API key can use wins. Override with GEMINI_MODEL.
MODELS = ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash", "gemini-2.5-flash"]
MAX_ROUNDS = 8
DEFAULT_QUESTION = (
    "I'm screening pain relievers. Which of naproxen, aspirin and caffeine is structurally closest to "
    "ibuprofen? What are ibuprofen's main GHS hazards, and what does PTGS2, the enzyme it inhibits, do? "
    "Cite a source for every fact."
)
SYSTEM = (
    "You are a careful research assistant for chemists and biologists. Use the ChemStack tools for every "
    "chemical or biological fact instead of answering from memory. After each fact, cite the source_url the "
    "tool returned. When a result came from run_chem_analysis, say that it was computed with RDKit in a "
    "Sandcovery sandbox. If sources disagree, say so. Keep the answer short and end with a Sources list."
)


def short(value: Any, limit: int = 160) -> str:
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    return text if len(text) <= limit else text[: limit - 3] + "..."


def for_model(result: dict[str, Any]) -> dict[str, Any]:
    """Drop bulky fields (SVG drawings) before handing a tool result to the model."""
    if "images" in result:
        result = {**result, "images": [{"label": i.get("label"), "svg": "(drawing omitted)"} for i in result["images"]]}
    return result


async def run(question: str, url: str, model_override: str | None) -> None:
    load_dotenv()
    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit("Set GEMINI_API_KEY (in the environment or .env).")
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    async with streamable_http_client(url) as streams:
        async with ClientSession(streams[0], streams[1]) as session:
            info = await session.initialize()
            tools = (await session.list_tools()).tools
            print(f"Connected to {info.server_info.name} {info.server_info.version} at {url}")
            print(f"Discovered {len(tools)} tools: {', '.join(t.name for t in tools)}\n")

            declarations = [
                types.FunctionDeclaration(name=t.name, description=t.description or "", parameters_json_schema=t.input_schema)
                for t in tools
            ]
            config = types.GenerateContentConfig(
                system_instruction=SYSTEM,
                tools=[types.Tool(function_declarations=declarations)],
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            )
            contents: list[types.Content] = [types.Content(role="user", parts=[types.Part.from_text(text=question)])]
            print(textwrap.fill(f"Question: {question}", 100), "\n")

            candidates = [model_override] if model_override else ([os.environ["GEMINI_MODEL"]] if os.environ.get("GEMINI_MODEL") else MODELS)
            model = None
            started = time.monotonic()
            for round_number in range(1, MAX_ROUNDS + 1):
                response = None
                for name in ([model] if model else candidates):
                    try:
                        response = await client.aio.models.generate_content(model=name, contents=contents, config=config)
                        if model is None:
                            model = name
                            print(f"Model: {model}\n")
                        break
                    except errors.ClientError as exc:
                        if model is None and exc.code in (400, 403, 404):
                            continue  # this key cannot use that model; try the next one
                        raise
                if response is None:
                    sys.exit("None of the Gemini models are available to this API key. Set GEMINI_MODEL.")

                content = response.candidates[0].content
                contents.append(content)  # keeps Gemini's thought signatures for the next turn
                calls = [p.function_call for p in content.parts or [] if p.function_call]
                if not calls:
                    print("Answer:\n")
                    print(response.text)
                    rounds = round_number - 1
                    print(f"\n({rounds} tool round{'' if rounds == 1 else 's'}, {time.monotonic() - started:.1f} s)")
                    return

                replies = []
                for call in calls:
                    args = dict(call.args or {})
                    print(f"→ {call.name}({short(args, 120)})")
                    t0 = time.monotonic()
                    result = await session.call_tool(call.name, args)
                    data = result.structured_content or {"text": " ".join(c.text for c in result.content if getattr(c, "text", None))}
                    note = data.get("source_url") or (data.get("sandbox") or {}).get("sandbox_id") or ""
                    print(f"  ← {'error' if result.is_error else 'ok'} in {time.monotonic() - t0:.1f} s  {short(note, 90)}")
                    replies.append(types.Part.from_function_response(name=call.name, response=for_model(data)))
                contents.append(types.Content(role="user", parts=replies))
                print()

            print(f"Stopped after {MAX_ROUNDS} rounds without a final answer.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask a Gemini agent a question it answers with ChemStack's MCP tools.")
    parser.add_argument("question", nargs="?", default=DEFAULT_QUESTION)
    parser.add_argument("--url", default=os.environ.get("CHEMSTACK_MCP_URL", DEFAULT_URL), help="ChemStack MCP endpoint")
    parser.add_argument("--model", default=None, help="Gemini model id (default: newest available Flash)")
    parser.add_argument("--discover", action="store_true", help="find the endpoint through Wellknown (live, owner verified MCP servers only)")
    args = parser.parse_args()
    if args.discover:
        args.url = asyncio.run(discover())
    asyncio.run(run(args.question, args.url, args.model))


async def discover(need: str = "chemistry") -> str:
    """Ask Wellknown for a live, owner verified chemistry MCP server and return its endpoint."""
    import httpx

    from find_on_wellknown import endpoint_of, find_server

    async with httpx.AsyncClient(timeout=20) as client:
        summary, record = await find_server(need, client)
    url = endpoint_of(record)
    print(f'Wellknown "{need}": {summary["total"]} results, trusted: {", ".join(summary["trusted"])}; using {url}\n')
    return url


if __name__ == "__main__":
    main()
