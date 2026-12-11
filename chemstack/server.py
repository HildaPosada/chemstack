"""ChemStack MCP server.

Run locally for Claude Code or Claude Desktop (stdio):
    python -m chemstack.server

Run as a remote server for any MCP client (streamable HTTP):
    python -m chemstack.server --http
"""

from __future__ import annotations

import argparse
import logging
import os
from typing import Annotated, Any

from pydantic import Field

from mcp.server.mcpserver import MCPServer

from . import __version__, ncbi, pubchem, uniprot
from .env import load_dotenv
from .http import NotFound

load_dotenv()

# httpx logs full request URLs at INFO, and NCBI requests carry the API key
# as a query parameter. Keep those URLs out of every log.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

INSTRUCTIONS = """ChemStack gives you real chemistry and biology data instead of guesses.
Every result includes a source_url; show it to the person so they can check the answer.
Chemistry: start with compound_lookup to get a PubChem CID, then pass that CID to
compound_properties or safety_summary. Safety data comes from public GHS
notifications and does not replace the supplier's Safety Data Sheet.
Biology: protein_lookup (UniProt) explains what a protein does and which diseases
it is linked to; gene_search (NCBI Gene) gives the gene's location, summary and
how many PubMed articles cite it. Both default to human; pass organism to change it."""

mcp = MCPServer(
    name="ChemStack",
    title="ChemStack",
    description="Grounded chemistry and biology tools for AI agents, with a source link on every answer.",
    instructions=INSTRUCTIONS,
    website_url="https://github.com/HildaPosada/chemstack",
    version=__version__,
)

CompoundQuery = Annotated[
    str,
    Field(description="A compound name (aspirin), CAS number (50-78-2), SMILES string (CC(=O)OC1=CC=CC=C1C(=O)O) or PubChem CID (2244)."),
]
CidOrQuery = Annotated[
    str,
    Field(description="A PubChem CID from compound_lookup, or a name, CAS number or SMILES string."),
]


def _safety_sentence(name: str, ghs: dict[str, Any]) -> str:
    if not ghs.get("has_ghs_data"):
        return f"PubChem has no GHS classification on file for {name}."
    hazards = ghs["main_hazards"]
    parts = [f"{name}: signal word {ghs['signal_word'] or 'none'}"]
    if hazards:
        parts.append("main hazards " + "; ".join(hazards))
    else:
        parts.append("no hazard reported by most sources")
    sentence = ", ".join(parts) + f" (basis: {ghs['main_hazards_basis']})."
    if ghs["stricter_sources"]:
        sentence += (
            f" Stricter classification ({ghs['strictest_signal_word']}) from: "
            + ", ".join(ghs["stricter_sources"])
            + "; see all_hazards for every code and who reports it."
        )
    return sentence


def _not_found(query: str, exc: Exception) -> dict[str, Any]:
    return {
        "found": False,
        "query": query,
        "message": str(exc),
        "hint": "Check the spelling, try a common name or CAS number, or search PubChem directly.",
        "source_url": f"https://pubchem.ncbi.nlm.nih.gov/#query={query}",
    }


@mcp.tool(
    title="Look up a compound",
    description=(
        "Find a chemical compound in PubChem by name, CAS number, SMILES or CID. "
        "Returns its PubChem CID, formula, molecular weight, IUPAC name, SMILES, "
        "common synonyms and a source link."
    ),
)
async def compound_lookup(query: CompoundQuery) -> dict[str, Any]:
    try:
        match = await pubchem.resolve_cid(query)
        props = await pubchem.get_properties(match["cid"])
    except NotFound as exc:
        return _not_found(query, exc)
    syn = await pubchem.get_synonyms(match["cid"])
    return {
        "found": True,
        "query": query,
        "matched_as": match["matched_as"],
        "cid": props["cid"],
        "name": props["title"],
        "iupac_name": props["iupac_name"],
        "molecular_formula": props["molecular_formula"],
        "molecular_weight_g_per_mol": props["molecular_weight"],
        "smiles": props["smiles"],
        "inchikey": props["inchikey"],
        "cas_numbers": syn["cas_numbers"],
        "synonyms": syn["synonyms"],
        "other_matching_cids": match["other_cids"],
        "source": "PubChem",
        "source_url": pubchem.compound_url(props["cid"]),
    }


@mcp.tool(
    title="Get drug likeness properties",
    description=(
        "Get computed properties for a compound from PubChem: XLogP, topological polar "
        "surface area, hydrogen bond donors and acceptors, rotatable bonds and heavy atom "
        "count, plus a Lipinski rule of 5 verdict. Accepts a CID or any compound query."
    ),
)
async def compound_properties(query: CidOrQuery) -> dict[str, Any]:
    try:
        match = await pubchem.resolve_cid(query)
        props = await pubchem.get_properties(match["cid"])
    except NotFound as exc:
        return _not_found(query, exc)
    return {
        "found": True,
        "query": query,
        "cid": props["cid"],
        "name": props["title"],
        "molecular_formula": props["molecular_formula"],
        "molecular_weight_g_per_mol": props["molecular_weight"],
        "exact_mass": props["exact_mass"],
        "xlogp": props["xlogp"],
        "tpsa_angstrom2": props["tpsa"],
        "h_bond_donors": props["h_bond_donors"],
        "h_bond_acceptors": props["h_bond_acceptors"],
        "rotatable_bonds": props["rotatable_bonds"],
        "heavy_atoms": props["heavy_atoms"],
        "formal_charge": props["charge"],
        "lipinski_rule_of_5": pubchem.lipinski(props),
        "note": "Values are computed by PubChem, not measured.",
        "source": "PubChem",
        "source_url": pubchem.compound_url(props["cid"]),
    }


@mcp.tool(
    title="Summarize GHS safety hazards",
    description=(
        "Get the GHS hazard classification for a compound from PubChem. Leads with the "
        "majority view (hazards most companies report to ECHA, with percentages), then "
        "lists each reporting source separately and flags sources that classify it more "
        "strictly. Accepts a CID or any compound query. Not a replacement for a Safety Data Sheet."
    ),
)
async def safety_summary(query: CidOrQuery) -> dict[str, Any]:
    try:
        match = await pubchem.resolve_cid(query)
        props = await pubchem.get_properties(match["cid"])
    except NotFound as exc:
        return _not_found(query, exc)
    ghs = await pubchem.get_ghs(match["cid"])
    cid = props["cid"]
    result = {
        "found": True,
        "query": query,
        "cid": cid,
        "name": props["title"],
        "summary": _safety_sentence(props["title"] or query, ghs),
        **ghs,
        "disclaimer": (
            "Aggregated from public GHS notifications in PubChem. Always check the "
            "supplier's Safety Data Sheet before handling."
        ),
        "source": "PubChem (GHS Classification section)",
        "source_url": f"{pubchem.compound_url(cid)}#section=GHS-Classification",
    }
    if not ghs["has_ghs_data"]:
        result["message"] = "PubChem has no GHS classification on file for this compound."
    return result


Organism = Annotated[
    str,
    Field(description="Organism: a common name (human, mouse, rat, zebrafish, yeast, e. coli), a scientific name, an NCBI taxonomy ID, or 'any'."),
]


@mcp.tool(
    title="Look up a protein",
    description=(
        "Find a reviewed protein in UniProt (Swiss-Prot) by gene symbol (TP53) or protein "
        "name (insulin). Returns its accession, function, linked diseases with OMIM IDs, "
        "subcellular location, length and number of solved 3D structures, plus a source link."
    ),
)
async def protein_lookup(
    query: Annotated[str, Field(description="A gene symbol (TP53, BRCA1) or protein name (insulin, hemoglobin).")],
    organism: Organism = "human",
) -> dict[str, Any]:
    try:
        found = await uniprot.search_protein(query, organism)
    except NotFound as exc:
        return {
            "found": False,
            "query": query,
            "organism": organism,
            "message": str(exc),
            "hint": "Try the official gene symbol, a different organism, or organism='any'.",
            "source_url": "https://www.uniprot.org/uniprotkb?query=" + query.replace(" ", "+"),
        }
    best = found["best"]
    return {
        "found": True,
        "query": query,
        "matched_as": found["matched_as"],
        **best,
        "other_matches": [
            {k: o[k] for k in ("accession", "protein_name", "gene", "organism", "source_url")}
            for o in found["others"]
        ],
        "source": "UniProtKB/Swiss-Prot (reviewed entries)",
    }


@mcp.tool(
    title="Search for a gene",
    description=(
        "Find a gene in NCBI Gene by symbol (BRCA1) or keyword (insulin receptor). Returns "
        "the NCBI Gene ID, full name, aliases, chromosome location, NCBI's summary of what it "
        "does, OMIM IDs and how many PubMed articles NCBI links to it, plus source links."
    ),
)
async def gene_search(
    query: Annotated[str, Field(description="A gene symbol (BRCA1, TP53) or keyword (insulin receptor).")],
    organism: Organism = "human",
) -> dict[str, Any]:
    try:
        found = await ncbi.search_gene(query, organism)
    except NotFound as exc:
        return {
            "found": False,
            "query": query,
            "organism": organism,
            "message": str(exc),
            "hint": "Try the official gene symbol, a different organism, or organism='any'.",
            "source_url": "https://www.ncbi.nlm.nih.gov/gene/?term=" + query.replace(" ", "+"),
        }
    return {
        "found": True,
        "query": query,
        "matched_as": found["matched_as"],
        **found["best"],
        "other_matches": found["others"],
        "source": "NCBI Gene",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the ChemStack MCP server.")
    parser.add_argument("--http", action="store_true", help="Serve over streamable HTTP instead of stdio.")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()

    if args.http:
        mcp.run("streamable-http", host=args.host, port=args.port)
    else:
        mcp.run("stdio")


if __name__ == "__main__":
    main()
