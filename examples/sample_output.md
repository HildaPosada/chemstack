# Sample run: a Gemini agent using ChemStack

A real, unedited run of `python examples/gemini_agent.py` on Dec 11, 2026, against the hosted server at `https://chemstack.vercel.app/mcp`. Gemini discovered the tools on its own, called three of them in one round, and cited every fact. The first call took 36.6 s because it started a fresh Sandcovery sandbox; warm calls take about 5 s.

```text
Connected to ChemStack 0.1.0 at https://chemstack.vercel.app/mcp
Discovered 6 tools: compound_lookup, compound_properties, safety_summary, protein_lookup, gene_search, run_chem_analysis

Question: I'm screening pain relievers. Which of naproxen, aspirin and caffeine is structurally
closest to ibuprofen? What are ibuprofen's main GHS hazards, and what does PTGS2, the enzyme it
inhibits, do? Cite a source for every fact. 

Model: gemini-3.8-flash

→ run_chem_analysis({"molecules": ["ibuprofen", "naproxen", "aspirin", "caffeine"], "analysis": "similarity"})
  ← ok in 36.6 s  sbx_01a267d0-e309-7435-ad50-1b2d399dd3ed
→ safety_summary({"query": "ibuprofen"})
  ← ok in 0.3 s  https://pubchem.ncbi.nlm.nih.gov/compound/3672#section=GHS-Classification
→ protein_lookup({"organism": "human", "query": "PTGS2"})
  ← ok in 0.6 s  https://www.uniprot.org/uniprotkb/P35354/entry

Answer:
```

### Structural Similarity to Ibuprofen
Among the three candidates, **naproxen** is structurally closest to ibuprofen. Computed with RDKit in a Sandcovery sandbox (using Morgan fingerprints, radius 2, 2048 bits, and Tanimoto similarity):
- **Naproxen**: Tanimoto similarity = **0.421** (source: [PubChem Compound 156391](https://pubchem.ncbi.nlm.nih.gov/compound/156391))
- **Aspirin**: Tanimoto similarity = **0.195** (source: [PubChem Compound 2244](https://pubchem.ncbi.nlm.nih.gov/compound/2244))
- **Caffeine**: Tanimoto similarity = **0.087** (source: [PubChem Compound 2519](https://pubchem.ncbi.nlm.nih.gov/compound/2519))

*(Ibuprofen reference source: [PubChem Compound 3672](https://pubchem.ncbi.nlm.nih.gov/compound/3672))*

---

### Ibuprofen GHS Hazards
According to majority notifications from ECHA, the primary hazard classifications for ibuprofen (signal word: **Warning**) are (source: [PubChem GHS Classification](https://pubchem.ncbi.nlm.nih.gov/compound/3672#section=GHS-Classification)):
- **H302**: Harmful if swallowed (reported by 100% of notifying companies)
- **H319**: Causes serious eye irritation (reported by 72.0% of companies)
- **H335**: May cause respiratory irritation (reported by 70.8% of companies)

*Note on disagreement between sources:* Classifications differ between regulatory bodies. While ECHA classifies ibuprofen with the signal word **Warning**, NITE-CMC applies a stricter **Danger** classification, citing reproductive toxicity (H360: May damage fertility or the unborn child; H362: May cause harm to breast-fed children), specific target organ toxicity (H371, H373), and aquatic toxicity (H401, H411) (source: [PubChem GHS Classification](https://pubchem.ncbi.nlm.nih.gov/compound/3672#section=GHS-Classification)).

---

### Function of PTGS2 (COX-2)
**PTGS2** (Prostaglandin G/H synthase 2, or COX-2) acts as a dual cyclooxygenase and peroxidase in the biosynthesis of prostanoids (prostaglandins and thromboxanes) from arachidonic acid, playing a critical role in mediating the inflammatory response (source: [UniProtKB P35354](https://www.uniprot.org/uniprotkb/P35354/entry)). It oxygenates arachidonic acid to prostaglandin $\text{G}_2$ ($\text{PGG}_2$) and subsequently reduces $\text{PGG}_2$ to prostaglandin $\text{H}_2$ ($\text{PGH}_2$), the common precursor for 2-series prostanoids (source: [UniProtKB P35354](https://www.uniprot.org/uniprotkb/P35354/entry)).

---

### Sources
- [PubChem: Ibuprofen (CID 3672)](https://pubchem.ncbi.nlm.nih.gov/compound/3672)
- [PubChem: Naproxen (CID 156391)](https://pubchem.ncbi.nlm.nih.gov/compound/156391)
- [PubChem: Aspirin (CID 2244)](https://pubchem.ncbi.nlm.nih.gov/compound/2244)
- [PubChem: Caffeine (CID 2519)](https://pubchem.ncbi.nlm.nih.gov/compound/2519)
- [PubChem: Ibuprofen GHS Classification](https://pubchem.ncbi.nlm.nih.gov/compound/3672#section=GHS-Classification)
- [UniProtKB: Human PTGS2 / Prostaglandin G/H synthase 2 (P35354)](https://www.uniprot.org/uniprotkb/P35354/entry)

_Run time: 89.2 s for one tool round (three calls) plus the answer._
