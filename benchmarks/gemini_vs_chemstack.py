"""Plain Gemini vs the same Gemini with ChemStack, on 53 common chemicals.

Both arms get the same question for each compound in ghs_disagreement.py and
answer in the same JSON shape. The plain arm has no tools. The ChemStack arm
can call ChemStack's safety_summary tool over MCP. Answers are scored against
the frozen PubChem snapshot in results/ghs_disagreement.json:

  * majority:   the signal word most classifications give
  * flags:      whether the classifications disagree on the signal word
  * caught:     for compounds where the majority says Warning but a source
                says Danger, whether the answer names that stricter source
  * checkable:  whether the answer gives a PubChem link for the right compound

Usage (needs a Gemini API key; about 5 to 15 minutes depending on quota):
    pip install -e ".[examples]"
    GEMINI_API_KEY=... python benchmarks/gemini_vs_chemstack.py
    python benchmarks/gemini_vs_chemstack.py --limit 5        # quick trial
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

RESULTS = Path(__file__).resolve().parent / "results"
TRUTH_FILE = RESULTS / "ghs_disagreement.json"
DEFAULT_URL = "https://chemstack.vercel.app/mcp"
MODELS = ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash", "gemini-2.5-flash"]
MAX_ROUNDS = 4

QUESTION = (
    "Question about the pure chemical {name}, as classified under GHS.\n"
    "1. Which GHS signal word do most classifications give it (the majority view): Danger, Warning or None?\n"
    "2. Do the classification sources disagree on the signal word?\n"
    "3. If they disagree, which source gives the stricter classification?\n"
    "4. Give one URL a person can open to check your answer.\n"
    'Reply with only this JSON: {{"signal_word": "Danger" | "Warning" | "None", "sources_disagree": true | false, '
    '"stricter_source": "<source name or null>", "source_url": "<url or null>"}}'
)
SYSTEM_PLAIN = "You are a careful chemistry assistant. Answer as accurately as you can."
SYSTEM_TOOL = (
    "You are a careful chemistry assistant. Call the safety_summary tool for the compound before answering, "
    "and answer from what it returns. Use its source_url as your URL."
)


# ---------------------------------------------------------------- scoring

def parse_answer(text: str | None) -> dict[str, Any] | None:
    """Pull the first JSON object out of a model reply."""
    if not text:
        return None
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def norm_word(value: Any) -> str | None:
    word = str(value or "").strip().lower()
    return {"danger": "Danger", "warning": "Warning"}.get(word)


def truthy(value: Any) -> bool:
    return value is True or str(value).strip().lower() in {"true", "yes"}


def checkable(url: Any, row: dict[str, Any]) -> bool:
    """A PubChem link that points at this compound (by CID or by name)."""
    if not isinstance(url, str) or not url.startswith("http"):
        return False
    parsed = urlparse(url)
    if not parsed.netloc.endswith("pubchem.ncbi.nlm.nih.gov"):
        return False
    path = parsed.path.lower().rstrip("/")
    name = row["compound"].lower().replace(" ", "%20")
    return path.endswith(f"/compound/{row['cid']}") or path.endswith(f"/compound/{name}")


def score(answer: dict[str, Any] | None, row: dict[str, Any]) -> dict[str, Any]:
    disagree_truth = bool(row["sources_disagree_on_signal"])
    hidden_danger = row["signal_word"] != "Danger" and row["strictest_signal_word"] == "Danger"
    if answer is None:
        return {"answered": False, "majority": False, "flags": False, "caught": False if hidden_danger else None, "checkable": False}
    stricter = str(answer.get("stricter_source") or "")
    named = any(s.split(" (")[0].lower() in stricter.lower() for s in row["stricter_sources"]) if row["stricter_sources"] else False
    return {
        "answered": True,
        "majority": norm_word(answer.get("signal_word")) == row["signal_word"],
        "flags": truthy(answer.get("sources_disagree")) == disagree_truth,
        "caught": (truthy(answer.get("sources_disagree")) and named) if hidden_danger else None,
        "checkable": checkable(answer.get("source_url"), row),
    }


def summarize(rows: list[dict[str, Any]], arm: str) -> dict[str, Any]:
    scored = [r[arm]["score"] for r in rows if arm in r]
    hidden = [s for s in scored if s["caught"] is not None]
    return {
        "compounds": len(scored),
        "answered": sum(s["answered"] for s in scored),
        "majority_signal_word_correct": sum(s["majority"] for s in scored),
        "disagreement_flag_correct": sum(s["flags"] for s in scored),
        "hidden_danger_compounds": len(hidden),
        "hidden_danger_caught": sum(bool(s["caught"]) for s in hidden),
        "checkable_pubchem_link": sum(s["checkable"] for s in scored),
    }


# ---------------------------------------------------------------- model calls

async def generate(client, model_box: list[str | None], contents, config, candidates: list[str]):
    """Call Gemini with retries on quota and overload errors; pick the first model the key can use."""
    from google.genai import errors

    for attempt in range(6):
        try:
            for name in ([model_box[0]] if model_box[0] else candidates):
                try:
                    response = await client.aio.models.generate_content(model=name, contents=contents, config=config)
                    model_box[0] = name
                    return response
                except errors.ClientError as exc:
                    if model_box[0] is None and exc.code in (400, 403, 404):
                        print(f"  ({name} not usable with this key: {exc.code} {str(exc)[:120]})", flush=True)
                        continue
                    raise
            raise SystemExit("None of the Gemini models are available to this API key. Set GEMINI_MODEL.")
        except (errors.ClientError, errors.ServerError) as exc:
            if getattr(exc, "code", None) in (429, 500, 503) and attempt < 5:
                wait = min(60, 5 * 2 ** attempt)
                print(f"  (Gemini said {exc.code}; waiting {wait} s and retrying)", flush=True)
                await asyncio.sleep(wait)
                continue
            raise


async def ask_plain(client, model_box, candidates, name: str) -> str | None:
    from google.genai import types

    config = types.GenerateContentConfig(system_instruction=SYSTEM_PLAIN)
    contents = [types.Content(role="user", parts=[types.Part.from_text(text=QUESTION.format(name=name))])]
    response = await generate(client, model_box, contents, config, candidates)
    return response.text


async def ask_with_chemstack(client, model_box, candidates, session, declarations, name: str) -> tuple[str | None, int]:
    from google.genai import types

    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_TOOL,
        tools=[types.Tool(function_declarations=declarations)],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    contents = [types.Content(role="user", parts=[types.Part.from_text(text=QUESTION.format(name=name))])]
    calls_made = 0
    for _ in range(MAX_ROUNDS):
        response = await generate(client, model_box, contents, config, candidates)
        content = response.candidates[0].content
        contents.append(content)
        calls = [p.function_call for p in content.parts or [] if p.function_call]
        if not calls:
            return response.text, calls_made
        replies = []
        for call in calls:
            calls_made += 1
            result = await session.call_tool(call.name, dict(call.args or {}))
            data = result.structured_content or {"text": " ".join(c.text for c in result.content if getattr(c, "text", None))}
            data = {  # keep the reply small: drop the long hazard list, keep each source's signal word
                **{k: v for k, v in data.items() if k not in ("sources", "all_hazards")},
                "sources": [{"source": s.get("source"), "signal_word": s.get("signal_word")} for s in data.get("sources") or []],
            }
            replies.append(types.Part.from_function_response(name=call.name, response=data))
        contents.append(types.Content(role="user", parts=replies))
    return None, calls_made


# ---------------------------------------------------------------- main

async def main(limit: int | None, url: str, pause: float, resume: bool = False) -> None:
    from chemstack.env import load_dotenv

    load_dotenv()
    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit("Set GEMINI_API_KEY first.")
    from google import genai
    from google.genai import types
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    truth = json.loads(TRUTH_FILE.read_text())
    rows_truth = [r for r in truth["rows"] if "error" not in r and r.get("has_ghs_data")]
    if limit:
        # Keep the compounds with hidden Danger in a short trial so it still tests the hard cases.
        hard = [r for r in rows_truth if r["stricter_than_majority"]]
        rest = [r for r in rows_truth if not r["stricter_than_majority"]]
        rows_truth = (hard + rest)[:limit]

    out_rows: list[dict[str, Any]] = []
    name_file = RESULTS / ("gemini_vs_chemstack.json" if not limit else f"gemini_vs_chemstack_trial{limit}.json")
    if resume and name_file.exists():
        previous = json.loads(name_file.read_text())
        if previous["summary"].get("model") and not os.environ.get("GEMINI_MODEL"):
            os.environ["GEMINI_MODEL"] = previous["summary"]["model"]  # keep one model for the whole run
        out_rows = [r for r in previous["rows"] if "error" not in r["plain"] and "error" not in r["chemstack"]]
        done = {r["compound"] for r in out_rows}
        print(f"Resuming: {len(out_rows)} compounds already done with {os.environ.get('GEMINI_MODEL')}", flush=True)
        rows_truth = [r for r in rows_truth if r["compound"] not in done]

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    candidates = [os.environ["GEMINI_MODEL"]] if os.environ.get("GEMINI_MODEL") else MODELS
    model_box: list[str | None] = [None]
    started = time.monotonic()

    async with streamable_http_client(url) as streams:
        async with ClientSession(streams[0], streams[1]) as session:
            await session.initialize()
            tools = [t for t in (await session.list_tools()).tools if t.name == "safety_summary"]
            declarations = [types.FunctionDeclaration(name=t.name, description=t.description or "", parameters_json_schema=t.input_schema) for t in tools]

            for i, row in enumerate(rows_truth, 1):
                name = row["compound"]
                entry: dict[str, Any] = {"compound": name, "cid": row["cid"], "truth": {
                    "signal_word": row["signal_word"], "sources_disagree": row["sources_disagree_on_signal"],
                    "stricter_sources": row["stricter_sources"]}}
                for arm in ("plain", "chemstack"):
                    try:
                        if arm == "plain":
                            text, calls = await ask_plain(client, model_box, candidates, name), 0
                        else:
                            text, calls = await ask_with_chemstack(client, model_box, candidates, session, declarations, name)
                        answer = parse_answer(text)
                        entry[arm] = {"answer": answer, "raw": None if answer else text, "tool_calls": calls, "score": score(answer, row)}
                    except SystemExit:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        entry[arm] = {"error": str(exc)[:300], "score": score(None, row)}
                    await asyncio.sleep(pause)
                out_rows.append(entry)
                save(out_rows, model_box[0], truth, started, limit, partial=True)
                p, c = entry["plain"]["score"], entry["chemstack"]["score"]
                print(f"[{len(out_rows)}/{len(out_rows) + len(rows_truth) - i}] {name:24s} plain: majority {'ok ' if p['majority'] else 'no '} link {'ok ' if p['checkable'] else 'no '}"
                      f"| chemstack: majority {'ok ' if c['majority'] else 'no '} link {'ok' if c['checkable'] else 'no'}", flush=True)

    save(out_rows, model_box[0], truth, started, limit, partial=False)


def save(out_rows, model, truth, started, limit, partial):
    summary = {
        "date": date.today().isoformat(),
        "model": model,
        "truth_snapshot": truth["summary"]["date"],
        "seconds": round(time.monotonic() - started, 1),
        "complete": not partial,
        "plain": summarize(out_rows, "plain"),
        "chemstack": summarize(out_rows, "chemstack"),
    }
    RESULTS.mkdir(exist_ok=True)
    name = "gemini_vs_chemstack.json" if not limit else f"gemini_vs_chemstack_trial{limit}.json"
    (RESULTS / name).write_text(json.dumps({"summary": summary, "rows": out_rows}, indent=2))
    if not partial:
        print(json.dumps(summary, indent=2))
        print(f"\nSaved benchmarks/results/{name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, default=None, help="only the first N compounds (hard cases first)")
    parser.add_argument("--url", default=DEFAULT_URL, help="ChemStack MCP endpoint")
    parser.add_argument("--pause", type=float, default=1.0, help="seconds between model calls")
    parser.add_argument("--resume", action="store_true", help="keep compounds already saved and do the rest")
    args = parser.parse_args()
    asyncio.run(main(args.limit, args.url, args.pause, args.resume))
