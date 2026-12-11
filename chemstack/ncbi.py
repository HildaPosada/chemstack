"""NCBI Gene access through Entrez E-utilities.

Uses NCBI_API_KEY when it is set (10 requests per second instead of 3).
The key is sent as a query parameter, so request URLs must never be logged.
"""

from __future__ import annotations

import os
import re
from typing import Any

from .http import CachedClient, NotFound, get_client
from .organisms import resolve_taxon

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
GENE_PAGE = "https://www.ncbi.nlm.nih.gov/gene/{gid}"
PUBMED_FOR_GENE = "https://pubmed.ncbi.nlm.nih.gov/?linkname=gene_pubmed&from_uid={gid}"
SYMBOL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-.@]{0,19}$")
TOOL_NAME = "chemstack"


def gene_url(gene_id: int | str) -> str:
    return GENE_PAGE.format(gid=gene_id)


def _params(extra: dict[str, Any]) -> dict[str, Any]:
    params = {"retmode": "json", "tool": TOOL_NAME, **extra}
    key = os.environ.get("NCBI_API_KEY", "").strip()
    if key:
        params["api_key"] = key
    return params


def _organism_term(organism: str | None) -> str:
    taxon = resolve_taxon(organism)
    if taxon:
        return f" AND txid{taxon}[Organism:exp]"
    if organism and organism.strip().lower() not in ("", "any", "all"):
        return f' AND "{organism.strip()}"[Organism]'
    return ""


async def _esearch_gene(term: str, limit: int, client: CachedClient) -> list[str]:
    data = await client.get_json(f"{EUTILS}/esearch.fcgi", params=_params({
        "db": "gene", "term": term, "retmax": str(limit), "sort": "relevance",
    }))
    return data.get("esearchresult", {}).get("idlist", [])


async def pubmed_count(gene_id: str, client: CachedClient | None = None) -> int | None:
    """Number of PubMed articles NCBI links to this gene."""
    client = client or get_client()
    data = await client.get_json(f"{EUTILS}/elink.fcgi", params=_params({
        "dbfrom": "gene", "db": "pubmed", "id": gene_id, "linkname": "gene_pubmed",
    }))
    for linkset in data.get("linksets", []):
        for db in linkset.get("linksetdbs", []):
            if db.get("linkname") == "gene_pubmed":
                return len(db.get("links", []))
    return 0


def summarize_gene(uid: str, doc: dict[str, Any]) -> dict[str, Any]:
    organism = doc.get("organism", {})
    aliases = [a.strip() for a in (doc.get("otheraliases") or "").split(",") if a.strip()]
    info = (doc.get("genomicinfo") or [{}])[0]
    return {
        "gene_id": int(uid),
        "symbol": doc.get("name"),
        "full_name": doc.get("description"),
        "aliases": aliases[:8],
        "organism": organism.get("scientificname"),
        "taxon_id": organism.get("taxid"),
        "chromosome": doc.get("chromosome") or None,
        "map_location": doc.get("maplocation") or None,
        "exon_count": info.get("exoncount"),
        "summary": doc.get("summary") or None,
        "omim_ids": doc.get("mim") or [],
        "source_url": gene_url(uid),
    }


async def search_gene(query: str, organism: str | None = "human", limit: int = 5,
                      client: CachedClient | None = None) -> dict[str, Any]:
    client = client or get_client()
    q = query.strip()
    if not q:
        raise ValueError("Give a gene symbol (BRCA1) or keyword (insulin receptor).")
    org = _organism_term(organism)

    ids: list[str] = []
    matched_as = "symbol"
    if SYMBOL_RE.match(q):
        ids = await _esearch_gene(f"{q}[sym]{org}", limit, client)
    if not ids:
        # "insulin receptor" should find INSR, not IRS1 (insulin receptor
        # substrate 1), so try an exact full name match before free text.
        matched_as = "full_name"
        ids = await _esearch_gene(f'"{q.replace(chr(34), "")}"[Gene Full Name]{org}', limit, client)
    if not ids:
        matched_as = "keyword"
        ids = await _esearch_gene(f"({q}){org} AND alive[prop]", limit, client)
    if not ids:
        where = f" in {organism}" if organism else ""
        raise NotFound(f"NCBI Gene has no gene matching '{q}'{where}.")

    data = await client.get_json(f"{EUTILS}/esummary.fcgi", params=_params({"db": "gene", "id": ",".join(ids)}))
    result = data.get("result", {})
    genes = [summarize_gene(uid, result[uid]) for uid in result.get("uids", ids) if uid in result]
    if not genes:
        raise NotFound(f"NCBI Gene returned no details for '{q}'.")

    best = genes[0]
    best["pubmed_article_count"] = await pubmed_count(str(best["gene_id"]), client)
    best["pubmed_url"] = PUBMED_FOR_GENE.format(gid=best["gene_id"])
    others = [{k: g[k] for k in ("gene_id", "symbol", "full_name", "organism", "source_url")} for g in genes[1:]]
    return {"matched_as": matched_as, "best": best, "others": others}
