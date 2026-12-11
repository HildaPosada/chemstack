"""Fixed RDKit analysis script that runs inside a Sandcovery sandbox.

ChemStack uploads this one script and never runs code supplied by an agent.
Molecules arrive as data in a JSON file; the result is printed as JSON.
Written for Python 3.9, the interpreter on the sandbox's Amazon Linux image.
"""

import json
import sys

from rdkit import Chem, DataStructs, RDLogger
from rdkit.Chem import QED, Crippen, Descriptors, Lipinski, rdFingerprintGenerator, rdMolDescriptors
from rdkit.Chem.Draw import rdMolDraw2D

RDLogger.DisableLog("rdApp.*")

MAX_SVG_MOLECULES = 6


def load(molecules):
    parsed, errors = [], []
    for item in molecules:
        mol = Chem.MolFromSmiles(item["smiles"])
        if mol is None:
            errors.append({"label": item["label"], "smiles": item["smiles"], "error": "RDKit could not parse this SMILES"})
        else:
            parsed.append((item["label"], mol))
    return parsed, errors


def descriptors(parsed):
    rows = []
    for label, mol in parsed:
        mw = Descriptors.MolWt(mol)
        logp = Crippen.MolLogP(mol)
        hbd = Lipinski.NumHDonors(mol)
        hba = Lipinski.NumHAcceptors(mol)
        tpsa = rdMolDescriptors.CalcTPSA(mol)
        rot = rdMolDescriptors.CalcNumRotatableBonds(mol)
        violations = sum([mw > 500, logp > 5, hbd > 5, hba > 10])
        rows.append({
            "label": label,
            "canonical_smiles": Chem.MolToSmiles(mol),
            "formula": rdMolDescriptors.CalcMolFormula(mol),
            "molecular_weight": round(mw, 2),
            "crippen_logp": round(logp, 2),
            "tpsa": round(tpsa, 2),
            "h_bond_donors": hbd,
            "h_bond_acceptors": hba,
            "rotatable_bonds": rot,
            "rings": rdMolDescriptors.CalcNumRings(mol),
            "aromatic_rings": rdMolDescriptors.CalcNumAromaticRings(mol),
            "fraction_csp3": round(rdMolDescriptors.CalcFractionCSP3(mol), 3),
            "heavy_atoms": mol.GetNumHeavyAtoms(),
            "qed": round(QED.qed(mol), 3),
            "lipinski_violations": violations,
            "veber_ok": rot <= 10 and tpsa <= 140,
        })
    return {"descriptors": rows}


def similarity(parsed):
    gen = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
    fps = [gen.GetFingerprint(mol) for _, mol in parsed]
    labels = [label for label, _ in parsed]
    matrix = []
    for i, fp in enumerate(fps):
        sims = DataStructs.BulkTanimotoSimilarity(fp, fps)
        matrix.append([round(s, 3) for s in sims])
    pairs = []
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            pairs.append({"a": labels[i], "b": labels[j], "tanimoto": matrix[i][j]})
    pairs.sort(key=lambda p: p["tanimoto"], reverse=True)
    reference = None
    if len(labels) > 1:
        ranked = sorted(
            ({"label": labels[j], "tanimoto": matrix[0][j]} for j in range(1, len(labels))),
            key=lambda r: r["tanimoto"],
            reverse=True,
        )
        reference = {"reference": labels[0], "ranked": ranked}
    return {
        "method": "Morgan fingerprints, radius 2, 2048 bits, Tanimoto similarity",
        "labels": labels,
        "matrix": matrix,
        "pairs_most_similar_first": pairs,
        "compared_to_first": reference,
    }


def substructure(parsed, pattern):
    query = Chem.MolFromSmarts(pattern) if pattern else None
    if query is None:
        return {"error": "Give a valid SMARTS or SMILES pattern, for example c1ccccc1 for a benzene ring or C(=O)[OH] for a carboxylic acid."}
    hits = []
    for label, mol in parsed:
        matches = mol.GetSubstructMatches(query)
        hits.append({"label": label, "contains_pattern": bool(matches), "match_count": len(matches)})
    return {"pattern": pattern, "results": hits}


def draw(parsed, pattern=None):
    query = Chem.MolFromSmarts(pattern) if pattern else None
    images = []
    for label, mol in parsed[:MAX_SVG_MOLECULES]:
        highlight = []
        if query is not None:
            for match in mol.GetSubstructMatches(query):
                highlight.extend(match)
        drawer = rdMolDraw2D.MolDraw2DSVG(320, 240)
        drawer.drawOptions().legendFontSize = 16
        drawer.DrawMolecule(mol, highlightAtoms=highlight or None, legend=label)
        drawer.FinishDrawing()
        images.append({"label": label, "svg": drawer.GetDrawingText()})
    return {"images": images, "note": f"Drew at most {MAX_SVG_MOLECULES} molecules." if len(parsed) > MAX_SVG_MOLECULES else None}


def main():
    with open(sys.argv[1]) as fh:
        job = json.load(fh)
    parsed, errors = load(job["molecules"])
    result = {"analysis": job["analysis"], "parse_errors": errors}
    if not parsed:
        result["error"] = "None of the molecules could be parsed."
    elif job["analysis"] == "descriptors":
        result.update(descriptors(parsed))
    elif job["analysis"] == "similarity":
        result.update(similarity(parsed))
    elif job["analysis"] == "substructure":
        result.update(substructure(parsed, job.get("pattern")))
    elif job["analysis"] == "draw":
        result.update(draw(parsed, job.get("pattern")))
    else:
        result["error"] = "Unknown analysis: " + str(job["analysis"])
    import rdkit
    result["rdkit_version"] = rdkit.__version__
    print(json.dumps(result))


if __name__ == "__main__":
    main()
