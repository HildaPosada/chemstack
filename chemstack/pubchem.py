"""PubChem access: compound lookup, computed properties and GHS safety data.

Uses PubChem PUG REST for identifiers and properties and PUG View for the
GHS classification section. Every result carries a ``source_url`` that a
person can open to check the answer.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from .http import CachedClient, NotFound, UpstreamError, get_client

PUG = "https://pubchem.ncbi.nlm.nih.gov/rest/pug"
PUG_VIEW = "https://pubchem.ncbi.nlm.nih.gov/rest/pug_view"
COMPOUND_PAGE = "https://pubchem.ncbi.nlm.nih.gov/compound/{cid}"

CAS_RE = re.compile(r"^\d{2,7}-\d{2}-\d$")
SMILES_CHARS_RE = re.compile(r"^[A-Za-z0-9@+\-\[\]\(\)\\/=#%.:*$]+$")
SMILES_HINT_RE = re.compile(r"[=#\[\]\(\)@/\\]")
HCODE_RE = re.compile(r"^(H\d{3}[A-Za-z]*(?:\+H\d{3}[A-Za-z]*)*)")

# PubChem renamed its SMILES properties in 2025 (CanonicalSMILES became
# ConnectivitySMILES, IsomericSMILES became SMILES). Ask for the new names
# first and fall back to the old ones if the server rejects them.
CORE_PROPS = [
    "Title",
    "MolecularFormula",
    "MolecularWeight",
    "IUPACName",
    "InChIKey",
    "XLogP",
    "ExactMass",
    "TPSA",
    "HBondDonorCount",
    "HBondAcceptorCount",
    "RotatableBondCount",
    "HeavyAtomCount",
    "Charge",
]
NEW_SMILES_PROPS = ["SMILES", "ConnectivitySMILES"]
OLD_SMILES_PROPS = ["IsomericSMILES", "CanonicalSMILES"]


def compound_url(cid: int) -> str:
    return COMPOUND_PAGE.format(cid=cid)


def _num(value: Any) -> float | int | None:
    """PubChem returns some numbers as strings (MolecularWeight); normalise them."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return int(f) if f.is_integer() and "." not in str(value) else f


def classify_query(query: str) -> str:
    """Guess whether a query is a CID, CAS number, SMILES string or a name."""
    q = query.strip()
    if q.isdigit():
        return "cid"
    if CAS_RE.match(q):
        return "cas"
    if " " not in q and SMILES_CHARS_RE.match(q) and SMILES_HINT_RE.search(q):
        return "smiles"
    return "name"


async def resolve_cid(query: str, client: CachedClient | None = None) -> dict[str, Any]:
    """Turn a name, CAS number, SMILES string or CID into a PubChem CID."""
    client = client or get_client()
    q = query.strip()
    if not q:
        raise ValueError("Give a compound name, CAS number, SMILES string or PubChem CID.")

    kind = classify_query(q)
    if kind == "cid":
        return {"cid": int(q), "matched_as": "cid", "other_cids": []}

    async def by_name(name: str) -> list[int]:
        data = await client.get_json(f"{PUG}/compound/name/{quote(name, safe='')}/cids/JSON")
        return [c for c in data.get("IdentifierList", {}).get("CID", []) if c]

    async def by_smiles(smiles: str) -> list[int]:
        data = await client.post_json(f"{PUG}/compound/smiles/cids/JSON", data={"smiles": smiles})
        return [c for c in data.get("IdentifierList", {}).get("CID", []) if c]

    cids: list[int] = []
    matched_as = kind
    if kind == "smiles":
        cids = await by_smiles(q)
    else:
        try:
            cids = await by_name(q)
        except NotFound:
            cids = []
        # A short all letter string such as "CCO" is both a possible name and
        # a SMILES string; try SMILES when the name lookup finds nothing.
        if not cids and " " not in q and SMILES_CHARS_RE.match(q):
            try:
                cids = await by_smiles(q)
                matched_as = "smiles"
            except (NotFound, UpstreamError):
                cids = []

    if not cids:
        raise NotFound(f"PubChem has no compound matching '{q}'.")
    return {"cid": cids[0], "matched_as": matched_as, "other_cids": cids[1:6]}


async def get_properties(cid: int, client: CachedClient | None = None) -> dict[str, Any]:
    client = client or get_client()

    async def fetch(props: list[str]) -> dict[str, Any]:
        url = f"{PUG}/compound/cid/{cid}/property/{','.join(props)}/JSON"
        data = await client.get_json(url)
        rows = data.get("PropertyTable", {}).get("Properties", [])
        if not rows:
            raise NotFound(f"PubChem has no properties for CID {cid}.")
        return rows[0]

    try:
        row = await fetch(CORE_PROPS + NEW_SMILES_PROPS)
    except UpstreamError as exc:
        if exc.status_code != 400:
            raise
        row = await fetch(CORE_PROPS + OLD_SMILES_PROPS)

    return {
        "cid": cid,
        "title": row.get("Title"),
        "molecular_formula": row.get("MolecularFormula"),
        "molecular_weight": _num(row.get("MolecularWeight")),
        "exact_mass": _num(row.get("ExactMass")),
        "iupac_name": row.get("IUPACName"),
        "inchikey": row.get("InChIKey"),
        "smiles": row.get("SMILES") or row.get("IsomericSMILES"),
        "connectivity_smiles": row.get("ConnectivitySMILES") or row.get("CanonicalSMILES"),
        "xlogp": _num(row.get("XLogP")),
        "tpsa": _num(row.get("TPSA")),
        "h_bond_donors": _num(row.get("HBondDonorCount")),
        "h_bond_acceptors": _num(row.get("HBondAcceptorCount")),
        "rotatable_bonds": _num(row.get("RotatableBondCount")),
        "heavy_atoms": _num(row.get("HeavyAtomCount")),
        "charge": _num(row.get("Charge")),
    }


async def get_synonyms(cid: int, limit: int = 10, client: CachedClient | None = None) -> dict[str, Any]:
    client = client or get_client()
    try:
        data = await client.get_json(f"{PUG}/compound/cid/{cid}/synonyms/JSON")
    except NotFound:
        return {"synonyms": [], "cas_numbers": []}
    info = data.get("InformationList", {}).get("Information", [])
    synonyms: list[str] = info[0].get("Synonym", []) if info else []
    cas = [s for s in synonyms if CAS_RE.match(s)]
    return {"synonyms": synonyms[:limit], "cas_numbers": cas[:3]}


def lipinski(props: dict[str, Any]) -> dict[str, Any]:
    """Lipinski rule of 5: a quick screen for oral drug likeness."""
    rules = [
        ("molecular_weight", "Molecular weight at most 500 g/mol", 500),
        ("xlogp", "XLogP at most 5", 5),
        ("h_bond_donors", "At most 5 hydrogen bond donors", 5),
        ("h_bond_acceptors", "At most 10 hydrogen bond acceptors", 10),
    ]
    checks = []
    violations = 0
    unknown = 0
    for key, label, limit in rules:
        value = props.get(key)
        if value is None:
            checks.append({"rule": label, "value": None, "passes": None})
            unknown += 1
            continue
        ok = value <= limit
        violations += 0 if ok else 1
        checks.append({"rule": label, "value": value, "passes": ok})
    if unknown:
        verdict = f"Incomplete: {unknown} value(s) missing from PubChem"
    elif violations <= 1:
        verdict = "Passes (at most one violation)"
    else:
        verdict = f"Fails ({violations} violations)"
    return {"violations": violations, "verdict": verdict, "checks": checks}


def _walk_sections(sections: list[dict[str, Any]]):
    for section in sections or []:
        yield section
        yield from _walk_sections(section.get("Section", []))


def _strings(value: dict[str, Any]) -> list[str]:
    return [s.get("String", "").strip() for s in value.get("StringWithMarkup", []) if s.get("String", "").strip()]


def _pictograms(value: dict[str, Any]) -> list[str]:
    names = []
    for s in value.get("StringWithMarkup", []):
        for m in s.get("Markup", []):
            label = m.get("Extra")
            if label and label not in names:
                names.append(label)
    return names


def parse_ghs(record: dict[str, Any]) -> dict[str, Any]:
    """Merge the GHS classification blocks that different sources report."""
    root = record.get("Record", {})
    references = {r.get("ReferenceNumber"): r.get("SourceName") for r in root.get("Reference", [])}

    pictograms: list[str] = []
    signals: set[str] = set()
    hazards: dict[str, str] = {}
    source_names: list[str] = []

    for section in _walk_sections(root.get("Section", [])):
        if section.get("TOCHeading") != "GHS Classification":
            continue
        for info in section.get("Information", []):
            name = info.get("Name", "")
            value = info.get("Value", {})
            source = references.get(info.get("ReferenceNumber"))
            if source and source not in source_names:
                source_names.append(source)
            if name.startswith("Pictogram"):
                for p in _pictograms(value):
                    if p not in pictograms:
                        pictograms.append(p)
            elif name == "Signal":
                signals.update(_strings(value))
            elif name == "GHS Hazard Statements":
                for text in _strings(value):
                    match = HCODE_RE.match(text)
                    code = match.group(1) if match else text
                    hazards.setdefault(code, text)

    if "Danger" in signals:
        signal = "Danger"
    elif "Warning" in signals:
        signal = "Warning"
    else:
        signal = None

    return {
        "signal_word": signal,
        "pictograms": pictograms,
        "hazard_statements": [hazards[k] for k in sorted(hazards)],
        "reporting_sources": source_names,
    }


async def get_ghs(cid: int, client: CachedClient | None = None) -> dict[str, Any]:
    client = client or get_client()
    url = f"{PUG_VIEW}/data/compound/{cid}/JSON"
    try:
        record = await client.get_json(url, params={"heading": "GHS Classification"})
    except NotFound:
        return {"signal_word": None, "pictograms": [], "hazard_statements": [], "reporting_sources": [], "has_ghs_data": False}
    parsed = parse_ghs(record)
    parsed["has_ghs_data"] = bool(parsed["hazard_statements"] or parsed["pictograms"] or parsed["signal_word"])
    return parsed
