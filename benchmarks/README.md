# Benchmark: how often do hazard sources disagree?

Run on 2026-12-12 with [`ghs_disagreement.py`](ghs_disagreement.py), which calls the same lookup and GHS parsing code that ChemStack's `safety_summary` tool uses. The list of 53 common lab chemicals and drugs (solvents, acids and bases, reagents, biology lab staples and common painkillers) was fixed in the script before any result was seen. Raw output: [`results/ghs_disagreement.json`](results/ghs_disagreement.json) and [`results/ghs_disagreement.csv`](results/ghs_disagreement.csv).

## Results

| Measure | Count |
| --- | --- |
| Compounds checked | 53 |
| Found in PubChem with GHS data | 53 |
| Classified by more than one source | 50 |
| Sources disagree on the signal word | 8 |
| Majority says Warning but at least one source says Danger | **6** |
| Hazard statements across all sources | 639 |
| Hazard statements in the majority view | 172 (27%) |
| Results that carry a PubChem source link | 53 of 53 |

A tool that returns a single classification per compound would show the majority view and drop the rest: 467 of 639 hazard statements, and every Danger classification in the table below. ChemStack returns the majority first, then every statement with the sources that report it, and flags stricter classifications by name.

## Where a stricter classification would be hidden

| Compound | PubChem CID | Majority signal word | Stricter source | Majority hazards of all reported |
| --- | --- | --- | --- | --- |
| aspirin | [2244](https://pubchem.ncbi.nlm.nih.gov/compound/2244#section=GHS-Classification) | Warning | NITE-CMC says Danger | 1 of 12 |
| ibuprofen | [3672](https://pubchem.ncbi.nlm.nih.gov/compound/3672#section=GHS-Classification) | Warning | NITE-CMC says Danger | 3 of 10 |
| acetaminophen | [1983](https://pubchem.ncbi.nlm.nih.gov/compound/1983#section=GHS-Classification) | Warning | NITE-CMC says Danger | 1 of 12 |
| caffeine | [2519](https://pubchem.ncbi.nlm.nih.gov/compound/2519#section=GHS-Classification) | Warning | NITE-CMC says Danger | 1 of 6 |
| dichloromethane | [6344](https://pubchem.ncbi.nlm.nih.gov/compound/6344#section=GHS-Classification) | Warning | NITE-CMC says Danger | 2 of 15 |
| edetic acid | [6049](https://pubchem.ncbi.nlm.nih.gov/compound/6049#section=GHS-Classification) | Warning | NITE-CMC says Danger | 1 of 15 |

Four of the six are everyday pain relievers or stimulants. These are hazard labels for the pure chemical as handled in a lab or plant, not advice about taking a medicine at normal doses.

## Limits

* One snapshot of PubChem on one day; classifications change as sources update.
* "Majority" means hazards reported by at least half of companies notifying ECHA, or the first listed source when ECHA has no entry. It is a summary rule, not a judgment about which source is right.
* 53 compounds is a small, hand picked list of common chemicals, not a random sample of PubChem.

Run it yourself: `pip install -e . && python benchmarks/ghs_disagreement.py` (about one minute).


# Benchmark: Gemini alone vs Gemini with ChemStack

Run on 2026-12-12 with [`gemini_vs_chemstack.py`](gemini_vs_chemstack.py) and `gemini-3.8-flash`, on a Mac, against the hosted server. Both arms get the same question per compound and answer in the same JSON shape; the plain arm has no tools, the ChemStack arm can call `safety_summary`. Answers are scored against the PubChem snapshot above. Raw output: [`results/gemini_vs_chemstack_trial12.json`](results/gemini_vs_chemstack_trial12.json).

The 12 compounds are the 6 where the majority says Warning but a source says Danger, plus the first 6 other compounds in the list (common solvents). The other 41 compounds were not run: a free tier quota made each call slow, and none of them has a hidden Danger classification.

| Measure | Gemini alone | Gemini with ChemStack |
| --- | --- | --- |
| Gave the majority signal word | 12 of 12 | 12 of 12 |
| Gave a PubChem link for the right compound | 12 of 12 | 12 of 12 |
| Named the source that says Danger, when the majority says Warning | **0 of 6** | **6 of 6** |

On its own, Gemini knew the sources disagree on all six hidden Danger compounds, but each time it named ECHA, which holds the Warning majority, as the stricter source. With ChemStack it named NITE-CMC every time, with one tool call per compound.

| Compound | PubChem majority | Stricter source | Gemini alone | Gemini with ChemStack |
| --- | --- | --- | --- | --- |
| dichloromethane | Warning | NITE-CMC | Warning, stricter: ECHA notified classifications | Warning, stricter: NITE-CMC |
| edetic acid | Warning | NITE-CMC | Warning, stricter: ECHA C&L Inventory | Warning, stricter: NITE-CMC |
| acetonitrile | Danger | none | Danger, stricter: none | Danger, stricter: none |
| chloroform | Danger | none | Danger, stricter: none | Danger, stricter: none |
| aspirin | Warning | NITE-CMC | Warning, stricter: ECHA C&L Inventory | Warning, stricter: NITE-CMC |
| caffeine | Warning | NITE-CMC | Warning, stricter: ECHA C&L Inventory | Warning, stricter: NITE-CMC |
| ibuprofen | Warning | NITE-CMC | Warning, stricter: ECHA C&L Inventory | Warning, stricter: NITE-CMC |
| acetaminophen | Warning | NITE-CMC | Warning, stricter: ECHA | Warning, stricter: NITE-CMC |
| acetone | Danger | none | Danger, stricter: none | Danger, stricter: none |
| ethanol | Danger | none | Danger, stricter: none | Danger, stricter: none |
| methanol | Danger | none | Danger, stricter: none | Danger, stricter: none |
| isopropanol | Danger | none | Danger, stricter: none | Danger, stricter: none |

Limits: one run, one model, 12 compounds. Majority answers and links were easy for both; the difference is in naming who disagrees, which is what a person needs in order to check the claim. Run it yourself with a Gemini key: `python benchmarks/gemini_vs_chemstack.py --limit 12` (add `--resume` to continue an interrupted run).
