"""Live tests against the real PubChem API.

Skipped unless CHEMSTACK_LIVE=1, so they never fail on a machine without
network access:
    CHEMSTACK_LIVE=1 pytest tests/test_live.py -v
"""

from __future__ import annotations

import os

import pytest

from chemstack import server

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(os.environ.get("CHEMSTACK_LIVE") != "1", reason="set CHEMSTACK_LIVE=1 to call PubChem"),
]

COMPOUNDS = [
    # name, cid, formula, rough molecular weight
    ("aspirin", 2244, "C9H8O4", 180.16),
    ("caffeine", 2519, "C8H10N4O2", 194.19),
    ("ibuprofen", 3672, "C13H18O2", 206.28),
]


@pytest.mark.parametrize("name,cid,formula,mw", COMPOUNDS)
async def test_lookup(name, cid, formula, mw):
    out = await server.compound_lookup(name)
    assert out["found"] and out["cid"] == cid
    assert out["molecular_formula"] == formula
    assert out["molecular_weight_g_per_mol"] == pytest.approx(mw, abs=0.05)
    assert out["source_url"].endswith(f"/compound/{cid}")


@pytest.mark.parametrize("name,cid,formula,mw", COMPOUNDS)
async def test_properties(name, cid, formula, mw):
    out = await server.compound_properties(str(cid))
    assert out["xlogp"] is not None
    assert out["lipinski_rule_of_5"]["verdict"].startswith("Passes")


@pytest.mark.parametrize("name,cid,formula,mw", COMPOUNDS)
async def test_safety(name, cid, formula, mw):
    out = await server.safety_summary(name)
    assert out["has_ghs_data"]
    assert out["signal_word"] in ("Warning", "Danger")
    assert any(h.startswith("H302") for h in out["main_hazards"])
    assert out["summary"].startswith(out["name"])


async def test_lookup_by_cas_and_smiles():
    assert (await server.compound_lookup("50-78-2"))["cid"] == 2244
    assert (await server.compound_lookup("CN1C=NC2=C1C(=O)N(C(=O)N2C)C"))["cid"] == 2519
