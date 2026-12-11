# ChemStack

**Grounded chemistry for AI agents.** ChemStack is an MCP server that lets any AI agent look up real chemistry data instead of guessing it, and every answer comes back with a link to its source.

Language models state molecular weights, hazards and drug properties with confidence and no citation. ChemStack connects agents to PubChem so researchers, students and clinicians get answers they can check, and the person stays in charge of the final call.

Built for [Agent Stack 48](https://lablab.build/ai-hackathons/agent-stack-48-ai-agents-hackathon) (Tools and Toolkits for AI Agents track).

## Tools

| Tool | Give it | Get back |
| --- | --- | --- |
| `compound_lookup` | a name, CAS number, SMILES string or PubChem CID | CID, formula, molecular weight, IUPAC name, SMILES, InChIKey, CAS numbers, synonyms |
| `compound_properties` | a CID or any compound query | XLogP, polar surface area, hydrogen bond donors and acceptors, rotatable bonds, heavy atoms, Lipinski rule of 5 verdict |
| `safety_summary` | a CID or any compound query | a one line summary, the majority GHS view with ECHA percentages, each reporting source separately, and stricter classifications flagged |

Every result includes `source_url`, a PubChem page a person can open to verify it.

Coming next in this build: `protein_lookup` (UniProt), `gene_search` (NCBI), and `run_chem_analysis`, which runs RDKit inside a short lived [Sandcovery](https://www.sandcovery.com) sandbox.

## Quick start

Requires Python 3.10 or newer.

```bash
git clone https://github.com/HildaPosada/chemstack.git
cd chemstack
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

Run it for a local MCP client such as Claude Code or Claude Desktop (stdio):

```bash
python -m chemstack.server
```

Run it as a remote server any MCP client can reach (streamable HTTP at `/mcp`):

```bash
python -m chemstack.server --http --host 0.0.0.0 --port 8000
```

### Connect it to Claude Code

```bash
claude mcp add chemstack -- python -m chemstack.server
```

Then ask something like: *"What are the GHS hazards of caffeine, and is ibuprofen within Lipinski's rule of 5? Cite your sources."*

## Configuration

Copy `.env.example` to `.env` and fill in the keys you have. The PubChem tools need no key.

| Variable | Used for |
| --- | --- |
| `SANDCOVERY_API_KEY` | running chemistry code in sandboxes (`run_chem_analysis`) |
| `NCBI_API_KEY` | higher NCBI rate limit for `gene_search` |
| `GEMINI_API_KEY` | the Gemini demo agent |

`.env` is ignored by git and must never be committed.

## How it works

```
AI agent ──MCP──> ChemStack server ──HTTPS──> PubChem PUG REST / PUG View
                     │
                     └─ caches every response and spaces requests per host
```

* Queries are classified as a CID, CAS number, SMILES string or name, then resolved to a PubChem CID.
* Responses are cached in memory for six hours and requests to each host are spaced out, so a live demo never trips PubChem's rate limit.
* GHS sources disagree, so ChemStack never flattens them. It leads with the majority view (hazards at least half of companies report to ECHA, with the percentage), lists every source separately, and flags any source that classifies the compound more strictly. Aspirin, for example, is mainly H302 (harmful if swallowed, 95.6% of ECHA notifications), while Japan's NITE-CMC classifies it as Danger.
* Values are computed by PubChem, not measured, and safety data does not replace a supplier's Safety Data Sheet. ChemStack says so in its answers.

## Tests

```bash
pytest                              # offline tests with recorded PubChem shaped responses
CHEMSTACK_LIVE=1 pytest tests/test_live.py -v   # real PubChem calls (aspirin, caffeine, ibuprofen)
```

## Data sources

* [PubChem](https://pubchem.ncbi.nlm.nih.gov/), National Library of Medicine, via [PUG REST](https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest) and PUG View

## License

MIT
