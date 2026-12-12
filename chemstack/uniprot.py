"""UniProt access: reviewed (Swiss-Prot) protein entries by gene or protein name."""

from __future__ import annotations

import re
from typing import Any

from .http import CachedClient, NotFound, get_client
from .organisms import resolve_taxon

SEARCH = "https://rest.uniprot.org/uniprotkb/search"
ENTRY_PAGE = "https://www.uniprot.org/uniprotkb/{acc}/entry"
FIELDS = ",".join([
    "accession",
    "id",
    "protein_name",
    "gene_names",
    "organism_name",
    "organism_id",
    "length",
    "cc_function",
    "cc_disease",
    "cc_subcellular_location",
    "xref_pdb",
])
MAX_FUNCTION_CHARS = 1200
# "(PubMed:11025664, PubMed:12524540)" citation lists inside UniProt text
PUBMED_REFS_RE = re.compile(r"\s*\((?:PubMed:\d+(?:,\s*)?)+\)")
PUBMED_ID_RE = re.compile(r"PubMed:(\d+)")


def entry_url(accession: str) -> str:
    return ENTRY_PAGE.format(acc=accession)


def _quote_term(term: str) -> str:
    term = term.strip().replace('"', "")
    return f'"{term}"' if " " in term else term


def _filters(taxon: int | None, organism: str | None) -> str:
    parts = ["reviewed:true"]
    if taxon:
        parts.append(f"organism_id:{taxon}")
    elif organism and organism.strip().lower() not in ("", "any", "all"):
        parts.append(f'organism_name:"{organism.strip()}"')
    return " AND ".join(parts)


def _texts(comment: dict[str, Any]) -> list[str]:
    return [t.get("value", "") for t in comment.get("texts", []) if t.get("value")]


def summarize_entry(entry: dict[str, Any]) -> dict[str, Any]:
    acc = entry.get("primaryAccession")
    desc = entry.get("proteinDescription", {})
    rec = desc.get("recommendedName") or (desc.get("submissionNames") or [{}])[0]
    name = rec.get("fullName", {}).get("value")
    alt = [a.get("fullName", {}).get("value") for a in desc.get("alternativeNames", []) if a.get("fullName")]

    genes = entry.get("genes", [])
    gene = genes[0].get("geneName", {}).get("value") if genes else None
    gene_synonyms = [s.get("value") for g in genes for s in g.get("synonyms", [])]

    function_text = None
    diseases = []
    locations: list[str] = []
    for c in entry.get("comments", []):
        kind = c.get("commentType")
        if kind == "FUNCTION" and function_text is None:
            function_text = " ".join(_texts(c)) or None
        elif kind == "DISEASE" and c.get("disease"):
            d = c["disease"]
            xref = d.get("diseaseCrossReference") or {}
            diseases.append({
                "name": d.get("diseaseId"),
                "acronym": d.get("acronym"),
                "description": d.get("description"),
                "omim": xref.get("id") if xref.get("database") == "MIM" else None,
            })
        elif kind == "SUBCELLULAR LOCATION":
            for loc in c.get("subcellularLocations", []):
                value = loc.get("location", {}).get("value")
                if value and value not in locations:
                    locations.append(value)

    function_citations = sorted(set(PUBMED_ID_RE.findall(function_text or "")))
    if function_text:
        function_text = PUBMED_REFS_RE.sub("", function_text).strip()
    if function_text and len(function_text) > MAX_FUNCTION_CHARS:
        function_text = function_text[:MAX_FUNCTION_CHARS].rsplit(" ", 1)[0] + "..."

    pdb = [x.get("id") for x in entry.get("uniProtKBCrossReferences", []) if x.get("database") == "PDB"]
    organism = entry.get("organism", {})

    return {
        "accession": acc,
        "entry_name": entry.get("uniProtkbId"),
        "protein_name": name,
        "alternative_names": alt[:5],
        "gene": gene,
        "gene_synonyms": gene_synonyms[:5],
        "organism": organism.get("scientificName"),
        "taxon_id": organism.get("taxonId"),
        "length_aa": entry.get("sequence", {}).get("length"),
        "function": function_text,
        "function_pubmed_ids": function_citations[:10],
        "function_citation_count": len(function_citations),
        "subcellular_locations": locations[:8],
        "diseases": diseases,
        "pdb_structure_count": len(pdb),
        "example_pdb_ids": pdb[:5],
        "source_url": entry_url(acc) if acc else None,
    }


async def search_protein(query: str, organism: str | None = "human", limit: int = 5,
                         client: CachedClient | None = None) -> dict[str, Any]:
    """Find reviewed UniProt entries: exact gene symbol first, then protein name, then free text."""
    client = client or get_client()
    q = query.strip()
    if not q:
        raise ValueError("Give a gene symbol (TP53) or protein name (insulin).")
    taxon = resolve_taxon(organism)
    filters = _filters(taxon, organism)

    strategies = []
    if " " not in q:
        strategies.append(("gene_symbol", f"gene_exact:{q}"))
    strategies.append(("protein_name", f"protein_name:{_quote_term(q)}"))
    strategies.append(("text", _quote_term(q)))

    for matched_as, term in strategies:
        data = await client.get_json(SEARCH, params={
            "query": f"({term}) AND {filters}",
            "fields": FIELDS,
            "format": "json",
            "size": str(limit),
        })
        results = data.get("results", [])
        if results:
            entries = [summarize_entry(r) for r in results]
            return {"matched_as": matched_as, "best": entries[0], "others": entries[1:]}

    where = f" in {organism}" if organism else ""
    raise NotFound(f"UniProt has no reviewed protein matching '{q}'{where}.")
