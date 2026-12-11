"""Offline tests: a mock transport answers with PubChem shaped JSON.

These check our parsing and tool output. tests/test_live.py checks the same
tools against the real PubChem API.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs, unquote

import httpx
import pytest

from chemstack import http as chttp
from chemstack import pubchem, server

ASPIRIN_PROPS = {
    "CID": 2244,
    "Title": "Aspirin",
    "MolecularFormula": "C9H8O4",
    "MolecularWeight": "180.16",
    "IUPACName": "2-acetyloxybenzoic acid",
    "InChIKey": "BSYNRYMUTXBXSQ-UHFFFAOYSA-N",
    "XLogP": 1.2,
    "ExactMass": "180.04225873",
    "TPSA": 63.6,
    "HBondDonorCount": 1,
    "HBondAcceptorCount": 4,
    "RotatableBondCount": 3,
    "HeavyAtomCount": 13,
    "Charge": 0,
    "SMILES": "CC(=O)OC1=CC=CC=C1C(=O)O",
    "ConnectivitySMILES": "CC(=O)OC1=CC=CC=C1C(=O)O",
}

ASPIRIN_GHS = {
    "Record": {
        "RecordType": "CID",
        "RecordNumber": 2244,
        "Section": [
            {
                "TOCHeading": "Safety and Hazards",
                "Section": [
                    {
                        "TOCHeading": "Hazards Identification",
                        "Section": [
                            {
                                "TOCHeading": "GHS Classification",
                                "Information": [
                                    {
                                        "ReferenceNumber": 1,
                                        "Name": "Pictogram(s)",
                                        "Value": {
                                            "StringWithMarkup": [
                                                {
                                                    "String": "  ",
                                                    "Markup": [
                                                        {"Start": 0, "Length": 1, "Type": "Icon", "Extra": "Irritant"}
                                                    ],
                                                }
                                            ]
                                        },
                                    },
                                    {"ReferenceNumber": 1, "Name": "Signal", "Value": {"StringWithMarkup": [{"String": "Warning"}]}},
                                    {
                                        "ReferenceNumber": 1,
                                        "Name": "GHS Hazard Statements",
                                        "Value": {
                                            "StringWithMarkup": [
                                                {"String": "H302 (99.6%): Harmful if swallowed [Warning Acute toxicity, oral]"}
                                            ]
                                        },
                                    },
                                    {
                                        "ReferenceNumber": 2,
                                        "Name": "GHS Hazard Statements",
                                        "Value": {
                                            "StringWithMarkup": [
                                                {"String": "H302: Harmful if swallowed [Warning Acute toxicity, oral]"},
                                                {"String": "H315: Causes skin irritation [Warning Skin corrosion/irritation]"},
                                            ]
                                        },
                                    },
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
        "Reference": [
            {"ReferenceNumber": 1, "SourceName": "European Chemicals Agency (ECHA)"},
            {"ReferenceNumber": 2, "SourceName": "Hazardous Substances Data Bank (HSDB)"},
        ],
    }
}


def make_handler(reject_new_smiles: bool = False):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = unquote(request.url.path)
        calls.append(f"{request.method} {path}")

        if path.endswith("/compound/name/aspirin/cids/JSON") or path.endswith("/compound/name/50-78-2/cids/JSON"):
            return httpx.Response(200, json={"IdentifierList": {"CID": [2244]}})
        if "/compound/name/" in path:
            return httpx.Response(404, json={"Fault": {"Code": "PUGREST.NotFound"}})
        if path.endswith("/compound/smiles/cids/JSON"):
            smiles = parse_qs(request.content.decode())["smiles"][0]
            cid = 2244 if smiles == "CC(=O)OC1=CC=CC=C1C(=O)O" else 0
            return httpx.Response(200, json={"IdentifierList": {"CID": [cid]}})
        if "/compound/cid/2244/property/" in path:
            if reject_new_smiles and "ConnectivitySMILES" in path:
                return httpx.Response(400, json={"Fault": {"Code": "PUGREST.BadRequest"}})
            row = dict(ASPIRIN_PROPS)
            if reject_new_smiles:
                row["IsomericSMILES"] = row.pop("SMILES")
                row["CanonicalSMILES"] = row.pop("ConnectivitySMILES")
            return httpx.Response(200, json={"PropertyTable": {"Properties": [row]}})
        if path.endswith("/compound/cid/2244/synonyms/JSON"):
            return httpx.Response(
                200,
                json={"InformationList": {"Information": [{"CID": 2244, "Synonym": ["aspirin", "ACETYLSALICYLIC ACID", "50-78-2", "Acetylsalicylic acid"]}]}},
            )
        if path.endswith("/pug_view/data/compound/2244/JSON"):
            return httpx.Response(200, json=ASPIRIN_GHS)
        return httpx.Response(404, json={"Fault": {"Code": "PUGREST.NotFound"}})

    return handler, calls


@pytest.fixture
def mock_pubchem():
    handler, calls = make_handler()
    chttp.set_client(chttp.CachedClient(transport=httpx.MockTransport(handler)))
    yield calls
    chttp.set_client(None)  # type: ignore[arg-type]


def test_classify_query():
    assert pubchem.classify_query("2244") == "cid"
    assert pubchem.classify_query("50-78-2") == "cas"
    assert pubchem.classify_query("CC(=O)OC1=CC=CC=C1C(=O)O") == "smiles"
    assert pubchem.classify_query("acetylsalicylic acid") == "name"
    assert pubchem.classify_query("caffeine") == "name"


@pytest.mark.asyncio
async def test_compound_lookup_by_name(mock_pubchem):
    out = await server.compound_lookup("aspirin")
    assert out["found"] is True
    assert out["cid"] == 2244
    assert out["molecular_formula"] == "C9H8O4"
    assert out["molecular_weight_g_per_mol"] == pytest.approx(180.16)
    assert out["cas_numbers"] == ["50-78-2"]
    assert out["source_url"] == "https://pubchem.ncbi.nlm.nih.gov/compound/2244"


@pytest.mark.asyncio
async def test_compound_lookup_by_cas_and_smiles(mock_pubchem):
    by_cas = await server.compound_lookup("50-78-2")
    by_smiles = await server.compound_lookup("CC(=O)OC1=CC=CC=C1C(=O)O")
    assert by_cas["cid"] == by_smiles["cid"] == 2244
    assert by_smiles["matched_as"] == "smiles"


@pytest.mark.asyncio
async def test_compound_lookup_not_found(mock_pubchem):
    out = await server.compound_lookup("notarealchemicalxyz")
    assert out["found"] is False
    assert "source_url" in out


@pytest.mark.asyncio
async def test_compound_properties_and_lipinski(mock_pubchem):
    out = await server.compound_properties("2244")
    assert out["xlogp"] == pytest.approx(1.2)
    assert out["h_bond_donors"] == 1
    assert out["tpsa_angstrom2"] == pytest.approx(63.6)
    assert out["lipinski_rule_of_5"]["violations"] == 0
    assert out["lipinski_rule_of_5"]["verdict"].startswith("Passes")


def test_lipinski_failure_and_missing():
    big = {"molecular_weight": 900.0, "xlogp": 7.5, "h_bond_donors": 6, "h_bond_acceptors": 12}
    assert pubchem.lipinski(big)["violations"] == 4
    assert pubchem.lipinski(big)["verdict"].startswith("Fails")
    partial = {"molecular_weight": 200.0, "xlogp": None, "h_bond_donors": 1, "h_bond_acceptors": 2}
    assert pubchem.lipinski(partial)["verdict"].startswith("Incomplete")


@pytest.mark.asyncio
async def test_old_smiles_property_names_fallback():
    handler, _ = make_handler(reject_new_smiles=True)
    client = chttp.CachedClient(transport=httpx.MockTransport(handler))
    props = await pubchem.get_properties(2244, client=client)
    assert props["smiles"] == "CC(=O)OC1=CC=CC=C1C(=O)O"
    assert props["connectivity_smiles"] == "CC(=O)OC1=CC=CC=C1C(=O)O"


@pytest.mark.asyncio
async def test_safety_summary_merges_sources(mock_pubchem):
    out = await server.safety_summary("aspirin")
    assert out["signal_word"] == "Warning"
    assert out["pictograms"] == ["Irritant"]
    codes = [h.split(":")[0].split(" ")[0] for h in out["hazard_statements"]]
    assert codes == ["H302", "H315"]
    assert out["reporting_sources"] == ["European Chemicals Agency (ECHA)", "Hazardous Substances Data Bank (HSDB)"]
    assert out["source_url"].endswith("#section=GHS-Classification")


@pytest.mark.asyncio
async def test_cache_avoids_repeat_calls(mock_pubchem):
    await server.compound_properties("2244")
    first = len(mock_pubchem)
    await server.compound_properties("2244")
    assert len(mock_pubchem) == first


@pytest.mark.asyncio
async def test_tools_registered():
    names = {t.name for t in await server.mcp.list_tools()}
    assert {"compound_lookup", "compound_properties", "safety_summary"} <= names
