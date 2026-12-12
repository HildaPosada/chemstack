"""Offline tests for protein_lookup (UniProt) and gene_search (NCBI Gene)."""

from __future__ import annotations

import httpx
import pytest

from chemstack import http as chttp
from chemstack import ncbi, organisms, server

TP53_ENTRY = {
    "primaryAccession": "P04637",
    "uniProtkbId": "P53_HUMAN",
    "organism": {"scientificName": "Homo sapiens", "taxonId": 9606},
    "proteinDescription": {
        "recommendedName": {"fullName": {"value": "Cellular tumor antigen p53"}},
        "alternativeNames": [{"fullName": {"value": "Tumor suppressor p53"}}],
    },
    "genes": [{"geneName": {"value": "TP53"}, "synonyms": [{"value": "P53"}]}],
    "comments": [
        {"commentType": "FUNCTION", "texts": [{"value": "Multifunctional transcription factor that induces cell cycle arrest (PubMed:11025664, PubMed:12524540). Acts as a tumor suppressor (PubMed:9840937)."}]},
        {"commentType": "SUBCELLULAR LOCATION", "subcellularLocations": [{"location": {"value": "Nucleus"}}, {"location": {"value": "Cytoplasm"}}]},
        {"commentType": "SUBCELLULAR LOCATION", "subcellularLocations": [{"location": {"value": "Nucleus"}}]},
        {"commentType": "DISEASE", "note": {"texts": [{"value": "TP53 is frequently mutated in cancers."}]}},
        {
            "commentType": "DISEASE",
            "disease": {
                "diseaseId": "Li-Fraumeni syndrome",
                "acronym": "LFS",
                "description": "An autosomal dominant familial cancer syndrome.",
                "diseaseCrossReference": {"database": "MIM", "id": "151623"},
            },
        },
    ],
    "uniProtKBCrossReferences": [{"database": "PDB", "id": "1A1U"}, {"database": "PDB", "id": "1AIE"}, {"database": "EMBL", "id": "X"}],
    "sequence": {"length": 393},
}

INS_ENTRY = {
    "primaryAccession": "P01308",
    "uniProtkbId": "INS_HUMAN",
    "organism": {"scientificName": "Homo sapiens", "taxonId": 9606},
    "proteinDescription": {"recommendedName": {"fullName": {"value": "Insulin"}}},
    "genes": [{"geneName": {"value": "INS"}}],
    "comments": [],
    "sequence": {"length": 110},
}

TP53_GENE = {
    "uid": "7157",
    "name": "TP53",
    "description": "tumor protein p53",
    "chromosome": "17",
    "maplocation": "17p13.1",
    "otheraliases": "BCC7, LFS1, P53",
    "summary": "This gene encodes a tumor suppressor protein.",
    "mim": ["191170"],
    "organism": {"scientificname": "Homo sapiens", "commonname": "human", "taxid": 9606},
    "genomicinfo": [{"exoncount": 13}],
}


def handler(request: httpx.Request) -> httpx.Response:
    url = request.url
    if url.host == "rest.uniprot.org":
        query = url.params["query"]
        if "gene_exact:TP53" in query and "organism_id:9606" in query:
            return httpx.Response(200, json={"results": [TP53_ENTRY]})
        if 'protein_name:insulin' in query:
            return httpx.Response(200, json={"results": [INS_ENTRY]})
        return httpx.Response(200, json={"results": []})

    if url.host == "eutils.ncbi.nlm.nih.gov":
        path = url.path
        if path.endswith("esearch.fcgi"):
            term = url.params["term"]
            if term.startswith("TP53[sym]") or term.startswith('"tumor protein p53"[Gene Full Name]'):
                return httpx.Response(200, json={"esearchresult": {"count": "1", "idlist": ["7157"]}})
            return httpx.Response(200, json={"esearchresult": {"count": "0", "idlist": []}})
        if path.endswith("esummary.fcgi"):
            return httpx.Response(200, json={"result": {"uids": ["7157"], "7157": TP53_GENE}})
        if path.endswith("elink.fcgi"):
            links = [str(i) for i in range(1234)]
            return httpx.Response(200, json={"linksets": [{"linksetdbs": [{"linkname": "gene_pubmed", "links": links}]}]})

    return httpx.Response(404, json={})


@pytest.fixture
def mock_apis(monkeypatch):
    monkeypatch.delenv("NCBI_API_KEY", raising=False)
    chttp.set_client(chttp.CachedClient(transport=httpx.MockTransport(handler)))
    yield
    chttp.set_client(None)  # type: ignore[arg-type]


def test_resolve_taxon():
    assert organisms.resolve_taxon("human") == 9606
    assert organisms.resolve_taxon("Mouse") == 10090
    assert organisms.resolve_taxon("559292") == 559292
    assert organisms.resolve_taxon("any") is None
    assert organisms.resolve_taxon("Some unlisted species") is None


@pytest.mark.asyncio
async def test_protein_lookup_by_gene_symbol(mock_apis):
    out = await server.protein_lookup("TP53")
    assert out["found"] and out["matched_as"] == "gene_symbol"
    assert out["accession"] == "P04637"
    assert out["length_aa"] == 393
    assert out["function"] == "Multifunctional transcription factor that induces cell cycle arrest. Acts as a tumor suppressor."
    assert out["function_citation_count"] == 3
    assert out["subcellular_locations"] == ["Nucleus", "Cytoplasm"]
    assert out["diseases"] == [{
        "name": "Li-Fraumeni syndrome",
        "acronym": "LFS",
        "description": "An autosomal dominant familial cancer syndrome.",
        "omim": "151623",
    }]
    assert out["pdb_structure_count"] == 2
    assert out["source_url"] == "https://www.uniprot.org/uniprotkb/P04637/entry"


@pytest.mark.asyncio
async def test_protein_lookup_falls_back_to_protein_name(mock_apis):
    out = await server.protein_lookup("insulin")
    assert out["found"] and out["matched_as"] == "protein_name"
    assert out["gene"] == "INS"


@pytest.mark.asyncio
async def test_protein_lookup_not_found(mock_apis):
    out = await server.protein_lookup("notaprotein", organism="mouse")
    assert out["found"] is False
    assert "mouse" in out["message"]


@pytest.mark.asyncio
async def test_gene_search_symbol(mock_apis):
    out = await server.gene_search("TP53")
    assert out["found"] and out["matched_as"] == "symbol"
    assert out["gene_id"] == 7157
    assert out["map_location"] == "17p13.1"
    assert out["aliases"] == ["BCC7", "LFS1", "P53"]
    assert out["pubmed_article_count"] == 1234
    assert out["source_url"] == "https://www.ncbi.nlm.nih.gov/gene/7157"


@pytest.mark.asyncio
async def test_gene_search_full_name(mock_apis):
    out = await server.gene_search("tumor protein p53")
    assert out["found"] and out["matched_as"] == "full_name"
    assert out["symbol"] == "TP53"


@pytest.mark.asyncio
async def test_gene_search_not_found(mock_apis):
    out = await server.gene_search("zzznotagene")
    assert out["found"] is False


def test_api_key_added_only_when_set(monkeypatch):
    monkeypatch.delenv("NCBI_API_KEY", raising=False)
    assert "api_key" not in ncbi._params({})
    monkeypatch.setenv("NCBI_API_KEY", "abc123")
    assert ncbi._params({})["api_key"] == "abc123"


def test_secrets_redacted_from_errors():
    text = '{"error":"API key invalid","api-key":"abc123"}'
    assert "abc123" not in chttp._redact(text, {"api_key": "abc123", "db": "gene"})
    assert "gene" in chttp._redact("db gene", {"api_key": "abc123", "db": "gene"})
