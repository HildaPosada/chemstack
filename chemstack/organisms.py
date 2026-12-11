"""Map common organism names to NCBI taxonomy IDs.

UniProt and NCBI both filter by taxonomy ID, so agents can say "human" or
"mouse" instead of remembering 9606 or 10090.
"""

from __future__ import annotations

COMMON_TAXA = {
    "human": 9606,
    "homo sapiens": 9606,
    "mouse": 10090,
    "mus musculus": 10090,
    "rat": 10116,
    "rattus norvegicus": 10116,
    "zebrafish": 7955,
    "danio rerio": 7955,
    "fruit fly": 7227,
    "fly": 7227,
    "drosophila melanogaster": 7227,
    "worm": 6239,
    "c. elegans": 6239,
    "caenorhabditis elegans": 6239,
    "yeast": 559292,
    "baker's yeast": 559292,
    "saccharomyces cerevisiae": 559292,
    "e. coli": 83333,
    "escherichia coli": 83333,
    "arabidopsis": 3702,
    "arabidopsis thaliana": 3702,
    "dog": 9615,
    "canis lupus familiaris": 9615,
    "cow": 9913,
    "bos taurus": 9913,
    "pig": 9823,
    "sus scrofa": 9823,
    "chicken": 9031,
    "gallus gallus": 9031,
}


def resolve_taxon(organism: str | int | None) -> int | None:
    """Return a taxonomy ID, or None when the organism should not be filtered."""
    if organism is None:
        return None
    if isinstance(organism, int):
        return organism
    value = organism.strip().lower()
    if value in ("", "any", "all"):
        return None
    if value.isdigit():
        return int(value)
    return COMMON_TAXA.get(value)
