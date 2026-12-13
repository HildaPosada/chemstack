"""How often do PubChem's GHS sources disagree about a common chemical?

Runs ChemStack's own safety_summary code (compound lookup plus GHS parsing)
over a fixed list of common lab chemicals and drugs, chosen before any
results were seen, and counts how often the sources disagree. A tool that
returns one signal word per compound hides every disagreement it finds;
ChemStack reports the majority view and flags the stricter ones.

Usage:
    python benchmarks/ghs_disagreement.py            # writes benchmarks/results/
"""

from __future__ import annotations

import asyncio
import csv
import json
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from chemstack.pubchem import SIGNAL_RANK, compound_url, get_ghs, resolve_cid  # noqa: E402

COMPOUNDS = [
    # Solvents
    "acetone", "ethanol", "methanol", "isopropanol", "acetonitrile",
    "dichloromethane", "chloroform", "toluene", "hexane", "diethyl ether",
    "ethyl acetate", "dimethyl sulfoxide", "tetrahydrofuran",
    "N,N-dimethylformamide", "benzene", "pyridine",
    # Acids, bases and oxidizers
    "acetic acid", "formic acid", "hydrochloric acid", "sulfuric acid",
    "nitric acid", "sodium hydroxide", "potassium hydroxide", "ammonia",
    "hydrogen peroxide", "sodium hypochlorite", "potassium permanganate",
    # Common reagents
    "formaldehyde", "phenol", "aniline", "triethylamine", "sodium azide",
    "sodium borohydride", "lithium aluminum hydride", "iodine", "bromine",
    "copper sulfate", "silver nitrate", "mercuric chloride",
    # Biology lab
    "ethidium bromide", "acrylamide", "sodium dodecyl sulfate", "tromethamine",
    "edetic acid", "glycerol",
    # Drugs
    "aspirin", "caffeine", "ibuprofen", "acetaminophen", "naproxen",
    "warfarin", "nicotine", "metformin",
]


async def check(name: str) -> dict:
    """Retry when PubChem says it is busy; a lookup failure is reported, never hidden."""
    for attempt in range(5):
        row = await check_once(name)
        if "busy" not in row.get("error", ""):
            return row
        await asyncio.sleep(5 * (attempt + 1))
    return row


async def check_once(name: str) -> dict:
    row: dict = {"compound": name}
    try:
        cid = (await resolve_cid(name))["cid"]
    except Exception as exc:  # noqa: BLE001
        row["error"] = f"lookup failed: {exc}"
        return row
    row["cid"] = cid
    row["source_url"] = compound_url(cid) + "#section=GHS-Classification"
    try:
        ghs = await get_ghs(cid)
    except Exception as exc:  # noqa: BLE001
        row["error"] = f"safety lookup failed: {exc}"
        return row
    sources = ghs["sources"]
    row["has_ghs_data"] = ghs["has_ghs_data"]
    row["n_sources"] = len(sources)
    row["signal_word"] = ghs["signal_word"]
    row["strictest_signal_word"] = ghs["strictest_signal_word"]
    row["stricter_sources"] = ghs["stricter_sources"]
    words = {s["signal_word"] for s in sources if s["signal_word"]}
    row["signal_words_seen"] = sorted(words, key=lambda w: SIGNAL_RANK.get(w, 0))
    row["sources_disagree_on_signal"] = len(words) > 1
    row["stricter_than_majority"] = bool(ghs["stricter_sources"])
    main_codes = {h.split(":")[0] for h in ghs["main_hazards"]}
    codes = [h["code"] for h in ghs["all_hazards"]]
    row["n_hazard_codes"] = len(codes)
    row["n_main_hazards"] = len(main_codes)
    row["n_outside_majority"] = len([c for c in codes if c not in main_codes])
    row["single_source_codes"] = [h["code"] for h in ghs["all_hazards"] if len(h["reported_by"]) == 1 and len(sources) > 1]
    return row


async def main() -> None:
    out_dir = Path(__file__).resolve().parent / "results"
    out_dir.mkdir(exist_ok=True)
    rows = []
    start = time.perf_counter()
    for name in COMPOUNDS:
        rows.append(await check(name))
        await asyncio.sleep(0.6)  # stay well under PubChem's request limit
    elapsed = time.perf_counter() - start

    ok = [r for r in rows if "error" not in r]
    ghs = [r for r in ok if r["has_ghs_data"]]
    multi = [r for r in ghs if r["n_sources"] > 1]
    disagree = [r for r in multi if r["sources_disagree_on_signal"]]
    stricter = [r for r in ghs if r["stricter_than_majority"]]
    danger_hidden = [r for r in ghs if r["signal_word"] != "Danger" and r["strictest_signal_word"] == "Danger"]
    outside = [r for r in ghs if r["n_outside_majority"] > 0]
    summary = {
        "date": date.today().isoformat(),
        "compounds": len(rows),
        "resolved": len(ok),
        "with_ghs_data": len(ghs),
        "with_more_than_one_source": len(multi),
        "sources_disagree_on_signal_word": len(disagree),
        "a_source_stricter_than_majority": len(stricter),
        "majority_not_danger_but_a_source_says_danger": len(danger_hidden),
        "hazard_codes_outside_majority_view": len(outside),
        "every_result_has_source_url": all("source_url" in r for r in ok),
        "seconds": round(elapsed, 1),
        "danger_hidden_compounds": [r["compound"] for r in danger_hidden],
        "stricter_compounds": [r["compound"] for r in stricter],
        "errors": [r for r in rows if "error" in r],
    }
    (out_dir / "ghs_disagreement.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2))
    with (out_dir / "ghs_disagreement.csv").open("w", newline="") as f:
        cols = ["compound", "cid", "n_sources", "signal_word", "strictest_signal_word", "stricter_sources",
                "n_hazard_codes", "n_main_hazards", "n_outside_majority", "source_url"]
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in ok:
            w.writerow({**r, "stricter_sources": "; ".join(r.get("stricter_sources", []))})
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
