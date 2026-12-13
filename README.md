# ChemStack

**Grounded chemistry and biology for AI agents.** ChemStack is an MCP server that lets any AI agent look up real chemistry and biology data instead of guessing it, and every answer comes back with a link to its source.

Language models state molecular weights, hazards and drug properties with confidence and no citation. ChemStack connects agents to PubChem, UniProt and NCBI so researchers, students and clinicians get answers they can check, and the person stays in charge of the final call.

**Live demo:** https://chemstack.vercel.app  ·  **MCP endpoint:** `https://chemstack.vercel.app/mcp` (streamable HTTP)  ·  **Listed and verified on [Wellknown](https://wellknown.network/agents/chemstack)**, where its live status and response time are checked independently

Built for [Agent Stack 48](https://lablab.build/ai-hackathons/agent-stack-48-ai-agents-hackathon) (Tools and Toolkits for AI Agents track).

## Tools

| Tool | Give it | Get back |
| --- | --- | --- |
| `compound_lookup` | a name, CAS number, SMILES string or PubChem CID | CID, formula, molecular weight, IUPAC name, SMILES, InChIKey, CAS numbers, synonyms |
| `compound_properties` | a CID or any compound query | XLogP, polar surface area, hydrogen bond donors and acceptors, rotatable bonds, heavy atoms, Lipinski rule of 5 verdict |
| `safety_summary` | a CID or any compound query | a one line summary, the majority GHS view with ECHA percentages, each reporting source separately, and stricter classifications flagged |
| `protein_lookup` | a gene symbol or protein name, plus an organism (default human) | UniProt accession, function, linked diseases with OMIM IDs, subcellular location, length, number of solved 3D structures |
| `gene_search` | a gene symbol or keyword, plus an organism (default human) | NCBI Gene ID, full name, aliases, chromosome location, NCBI summary, OMIM IDs, number of linked PubMed articles |
| `run_chem_analysis` | 1 to 20 molecules (names, CAS numbers, CIDs or SMILES) and an analysis | RDKit results computed in an isolated [Sandcovery](https://www.sandcovery.com) sandbox: `similarity` (Tanimoto on Morgan fingerprints), `substructure` (SMARTS matching), `descriptors` (QED, Lipinski, Veber and more) or `draw` (SVG structures) |

Every lookup includes `source_url`, a PubChem, UniProt or NCBI page a person can open to verify it. Every computation reports the sandbox it ran in.

## Why it matters: measured

Hazard sources often disagree, and a single answer hides that. We ran ChemStack's safety code over 53 common lab chemicals and drugs, a list fixed before any result was seen ([benchmark and raw data](benchmarks/README.md)):

* For **6 of 53**, the majority classification says Warning while at least one source says Danger: aspirin, ibuprofen, acetaminophen, caffeine, dichloromethane and EDTA.
* Across all sources PubChem lists **639 hazard statements**; only **172 (27%)** are in the majority view. A tool that returns one classification per compound drops the other 467.
* **53 of 53** results came back with a PubChem link a person can open to check them.
* **Gemini alone vs Gemini with ChemStack** (Gemini 3.8 Flash, same questions): both gave the majority signal word and a PubChem link every time, but on the 6 hidden Danger compounds Gemini alone named the stricter source correctly **0 of 6** times (it blamed ECHA, which holds the majority view). With ChemStack: **6 of 6**. [Details](benchmarks/README.md#benchmark-gemini-alone-vs-gemini-with-chemstack)

ChemStack returns the majority view first, then every statement with who reports it, and names the stricter sources instead of hiding them. These are hazard labels for the pure chemical, not advice about taking a medicine.

## Use the hosted server

Point any MCP client at `https://chemstack.vercel.app/mcp`. In Claude Code:

```bash
claude mcp add --transport http chemstack https://chemstack.vercel.app/mcp
```

Or use the JSON config most clients accept:

```json
{"mcpServers": {"chemstack": {"type": "http", "url": "https://chemstack.vercel.app/mcp"}}}
```

## Works with any agent: Gemini example

ChemStack is plain MCP, so it is not tied to one model. [`examples/gemini_agent.py`](examples/gemini_agent.py) connects a Gemini agent to the hosted server, lets it discover the tools, and has it answer with ChemStack's sources:

```bash
pip install -e ".[examples]"
export GEMINI_API_KEY=...        # or put it in .env
python examples/gemini_agent.py  # default question: ibuprofen analogs, hazards and its target PTGS2
python examples/gemini_agent.py "Is acetone more hazardous than ethanol? Cite sources."
```

It prints every tool call as it happens, then the cited answer. Set `GEMINI_MODEL` to pick a model; by default it uses the newest Flash model your key can reach.

In a [real run](examples/sample_output.md), Gemini 3.8 Flash discovered the tools on its own, called `run_chem_analysis`, `safety_summary` and `protein_lookup` in one round, found naproxen closest to ibuprofen (Tanimoto 0.42, computed in a Sandcovery sandbox), reported ibuprofen's majority GHS hazards while flagging NITE-CMC's stricter classification, and cited a PubChem or UniProt page for every fact.

## Found through Wellknown, not a hard coded URL

An agent should not have to trust a URL someone pasted. [`examples/find_on_wellknown.py`](examples/find_on_wellknown.py) does what an agent would do: it asks the [Wellknown](https://wellknown.network/agents/chemstack) index for a chemistry tool, keeps only MCP servers that are live and whose owner is verified, reads the endpoint from the record, connects and asks a question. No API key needed.

```bash
python examples/find_on_wellknown.py            # need "chemistry", compound aspirin
python examples/gemini_agent.py --discover      # the Gemini agent finds ChemStack the same way
```

On Dec 12, 2026, Wellknown returned 64 results for "chemistry", and ChemStack was the only one with a verified owner. Wellknown had checked it 27 times with 27 passes and a median response of 138 ms. The demo page's "Connect an agent" tab loads these numbers live from Wellknown's public API.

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

Run the full web app (demo page at `/`, MCP at `/mcp`), the same one deployed on Vercel:

```bash
pip install -e ".[web]" && uvicorn chemstack.web:app --port 8000
```

### Connect it to Claude Code

```bash
claude mcp add chemstack -- python -m chemstack.server
```

Then ask something like: *"What are the GHS hazards of caffeine, and is ibuprofen within Lipinski's rule of 5? Cite your sources."* or *"What does BRCA1 do, which diseases is it linked to, and how much has been published on it?"* or *"Which of naproxen, aspirin and caffeine is structurally closest to ibuprofen?"*

## Configuration

Copy `.env.example` to `.env` and fill in the keys you have. ChemStack reads `.env` on startup; values already set in the environment win. The PubChem and UniProt tools need no key.

| Variable | Used for |
| --- | --- |
| `SANDCOVERY_API_KEY` | running RDKit in sandboxes (`run_chem_analysis`) |
| `CHEMSTACK_SANDBOX_TTL` | optional, sandbox lifetime in seconds (default 1800) |
| `NCBI_API_KEY` | raises the NCBI limit for `gene_search` from 3 to 10 requests a second |
| `GEMINI_API_KEY` | the Gemini demo agent |

`.env` is ignored by git and must never be committed.

## How it works

```
AI agent ──MCP──> ChemStack server ──HTTPS──> PubChem (PUG REST, PUG View)
                     │                 ├──────> UniProt REST (reviewed entries)
                     │                 └──────> NCBI E-utilities (Gene, PubMed links)
                     ├─ caches every response and spaces requests per host
                     └──HTTPS──> Sandcovery sandbox (Amazon EC2 via Sandcovery routing)
                                   └─ fixed RDKit script, molecules passed as JSON data
```

* Queries are classified as a CID, CAS number, SMILES string or name, then resolved to a PubChem CID.
* Responses are cached in memory for six hours and requests to each host are spaced out, so a live demo never trips PubChem's rate limit.
* GHS sources disagree, so ChemStack never flattens them. It leads with the majority view (hazards at least half of companies report to ECHA, with the percentage), lists every source separately, and flags any source that classifies the compound more strictly. Aspirin, for example, is mainly H302 (harmful if swallowed, 95.6% of ECHA notifications), while Japan's NITE-CMC classifies it as Danger.
* `run_chem_analysis` never runs code an agent sends. ChemStack uploads one fixed RDKit script into a Sandcovery sandbox and passes molecules to it as data, so the computation is isolated from the server. The sandbox is created on the first call (about 45 seconds to install RDKit), reused for later calls (about 5 seconds each), and destroyed by Sandcovery at its TTL even if the server stops.
* Proteins are matched by exact gene symbol first, then protein name, then free text, always among reviewed (Swiss-Prot) entries. Genes are matched by symbol, then exact full name, then keyword, so "insulin receptor" finds INSR rather than IRS1.
* API keys never appear in logs or answers: request URL logging is switched off and any key an upstream service echoes back in an error is redacted.
* Values are computed by PubChem, not measured, and safety data does not replace a supplier's Safety Data Sheet. ChemStack says so in its answers.

## Tests

```bash
pytest                              # offline tests with recorded PubChem shaped responses
CHEMSTACK_LIVE=1 pytest tests/test_live.py -v   # real calls: aspirin, caffeine, ibuprofen, TP53, BRCA1, insulin
CHEMSTACK_LIVE=1 CHEMSTACK_LIVE_SANDBOX=1 pytest tests/test_live.py -v   # also a real Sandcovery sandbox (uses free vCPU hours)
```

## Limits

* ChemStack reports what PubChem, UniProt and NCBI say; it does not decide which hazard source is right. The person does, with the evidence in front of them.
* GHS labels describe the pure chemical. They are not dosing advice and do not replace a supplier's Safety Data Sheet.
* Properties are computed by PubChem, not measured in a lab.
* The first RDKit call starts a fresh sandbox and takes about 45 seconds; later calls take about 5 seconds.
* Public databases only: no proprietary compound libraries, and no clinical or patient data.

## Data sources

* [PubChem](https://pubchem.ncbi.nlm.nih.gov/), National Library of Medicine, via [PUG REST](https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest) and PUG View
* [UniProt](https://www.uniprot.org/), via the [UniProt REST API](https://www.uniprot.org/help/api)
* [NCBI Gene](https://www.ncbi.nlm.nih.gov/gene/) and PubMed links, via [Entrez E-utilities](https://www.ncbi.nlm.nih.gov/books/NBK25497/)
* [RDKit](https://www.rdkit.org/), open source cheminformatics, running in [Sandcovery](https://www.sandcovery.com) sandboxes

## License

MIT
