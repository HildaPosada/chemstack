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


PROTEINS = [
    # query, organism, accession, gene
    ("TP53", "human", "P04637", "TP53"),
    ("BRCA1", "human", "P38398", "BRCA1"),
    ("insulin", "human", "P01308", "INS"),
    ("Trp53", "mouse", "P02340", "Tp53"),
]


@pytest.mark.parametrize("query,organism,accession,gene", PROTEINS)
async def test_protein_lookup_live(query, organism, accession, gene):
    out = await server.protein_lookup(query, organism)
    assert out["found"] and out["accession"] == accession and out["gene"] == gene
    assert out["function"]
    assert out["source_url"].endswith(f"/{accession}/entry")


GENES = [
    # query, organism, gene id, symbol
    ("TP53", "human", 7157, "TP53"),
    ("BRCA1", "human", 672, "BRCA1"),
    ("insulin receptor", "human", 3643, "INSR"),
    ("Trp53", "mouse", 22059, "Trp53"),
]


@pytest.mark.parametrize("query,organism,gene_id,symbol", GENES)
async def test_gene_search_live(query, organism, gene_id, symbol):
    out = await server.gene_search(query, organism)
    assert out["found"] and out["gene_id"] == gene_id and out["symbol"] == symbol
    assert out["pubmed_article_count"] > 100
    assert out["summary"] or organism != "human"


sandbox_live = pytest.mark.skipif(
    os.environ.get("CHEMSTACK_LIVE_SANDBOX") != "1" or not os.environ.get("SANDCOVERY_API_KEY"),
    reason="set CHEMSTACK_LIVE_SANDBOX=1 and SANDCOVERY_API_KEY to use a real Sandcovery sandbox (uses free vCPU hours)",
)


@sandbox_live
async def test_run_chem_analysis_live():
    from chemstack.sandcovery import get_runner

    try:
        sim = await server.run_chem_analysis(["ibuprofen", "naproxen", "aspirin", "caffeine"], "similarity")
        assert sim["found"], sim
        assert sim["compared_to_first"]["ranked"][0]["label"] == "Naproxen"
        assert sim["sandbox"]["sandbox_id"].startswith("sbx_")
        desc = await server.run_chem_analysis(["aspirin"], "descriptors")
        assert desc["sandbox"]["cold_start"] is False
        assert desc["descriptors"][0]["formula"] == "C9H8O4"
    finally:
        await get_runner().shutdown()
