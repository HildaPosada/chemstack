"""Offline tests for run_chem_analysis with a fake Sandcovery API.

The fake runs ChemStack's real RDKit job script locally when RDKit is
installed here, otherwise it answers with a canned result.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
import pytest

from chemstack import sandcovery, server

JOB = Path(sandcovery.__file__).parent / "sandbox_job" / "rdkit_job.py"

try:
    import rdkit  # noqa: F401
    HAVE_RDKIT = True
except ImportError:
    HAVE_RDKIT = False


class FakeSandcovery:
    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.creates = 0
        self.deletes = 0
        self.commands: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-key"
        path = request.url.path
        if request.method == "POST" and path == "/api/v1/sandboxes":
            self.creates += 1
            return httpx.Response(201, json={
                "id": f"sbx_test{self.creates}",
                "status": "running",
                "provider": "ec2",
                "vcpu": 2,
                "memory_mib": 4096,
                "expires_at": "2099-01-01T00:00:00.000Z",
                "cost": {"estimated_micro_usd": 0, "hourly_micro_usd": 89248, "rate_card_version": "test"},
            })
        if request.method == "DELETE":
            self.deletes += 1
            return httpx.Response(200, json={"status": "destroyed"})
        if request.method == "PUT" and path.endswith("/files/content"):
            self.files[request.url.params["path"]] = request.content
            return httpx.Response(200, json={"path": request.url.params["path"]})
        if request.method == "POST" and path.endswith("/exec"):
            command = json.loads(request.content)["command"]
            self.commands.append(command)
            if command.startswith("python3 /opt/chemstack/rdkit_job.py"):
                job_path = command.split()[2].rstrip(";")
                return httpx.Response(200, json={"exit_code": 0, "stdout": self._run(self.files[job_path]), "stderr": ""})
            return httpx.Response(200, json={"exit_code": 0, "stdout": "ok\n", "stderr": ""})
        return httpx.Response(404, json={})

    def _run(self, job_bytes: bytes) -> str:
        if not HAVE_RDKIT:
            job = json.loads(job_bytes)
            labels = [m["label"] for m in job["molecules"]]
            return json.dumps({"analysis": job["analysis"], "parse_errors": [], "labels": labels, "rdkit_version": "fake"})
        with tempfile.NamedTemporaryFile("wb", suffix=".json", delete=False) as fh:
            fh.write(job_bytes)
        out = subprocess.run([sys.executable, str(JOB), fh.name], capture_output=True, text=True, check=True)
        return out.stdout


@pytest.fixture
def fake_sandbox():
    fake = FakeSandcovery()
    sandcovery.set_runner(sandcovery.SandcoveryRunner(api_key="test-key", transport=httpx.MockTransport(fake)))
    yield fake
    sandcovery.set_runner(None)


ASPIRIN = "CC(=O)OC1=CC=CC=C1C(=O)O"
IBUPROFEN = "CC(C)CC1=CC=C(C=C1)C(C)C(=O)O"
NAPROXEN = "COC1=CC2=CC=C(C=C2C=C1)C(C)C(=O)O"
CAFFEINE = "CN1C=NC2=C1C(=O)N(C(=O)N2C)C"


@pytest.mark.asyncio
async def test_sandbox_created_once_and_reused(fake_sandbox):
    first = await server.run_chem_analysis([ASPIRIN, IBUPROFEN], "similarity")
    second = await server.run_chem_analysis([ASPIRIN], "descriptors")
    assert first["found"] and second["found"]
    assert fake_sandbox.creates == 1
    assert first["sandbox"]["cold_start"] is True
    assert second["sandbox"]["cold_start"] is False
    assert first["sandbox"]["provider"] == "ec2"
    assert "/opt/chemstack/rdkit_job.py" in fake_sandbox.files
    # Only the fixed script is ever executed; molecules travel as a JSON file.
    runs = [c for c in fake_sandbox.commands if "rdkit_job.py" in c]
    assert all(c.startswith("python3 /opt/chemstack/rdkit_job.py /tmp/chemstack_job_") for c in runs)


@pytest.mark.asyncio
async def test_input_validation(fake_sandbox):
    assert (await server.run_chem_analysis([ASPIRIN], "similarity"))["found"] is False
    assert (await server.run_chem_analysis([ASPIRIN], "substructure"))["found"] is False
    assert (await server.run_chem_analysis([ASPIRIN] * 21, "descriptors"))["found"] is False
    assert fake_sandbox.creates == 0


@pytest.mark.asyncio
async def test_missing_api_key(monkeypatch):
    monkeypatch.delenv("SANDCOVERY_API_KEY", raising=False)
    sandcovery.set_runner(sandcovery.SandcoveryRunner())
    try:
        out = await server.run_chem_analysis([ASPIRIN], "descriptors")
    finally:
        sandcovery.set_runner(None)
    assert out["found"] is False and "SANDCOVERY_API_KEY" in out["message"]


@pytest.mark.skipif(not HAVE_RDKIT, reason="RDKit not installed locally")
@pytest.mark.asyncio
async def test_similarity_and_substructure_chemistry(fake_sandbox):
    sim = await server.run_chem_analysis([IBUPROFEN, NAPROXEN, ASPIRIN, CAFFEINE], "similarity")
    ranked = sim["compared_to_first"]["ranked"]
    assert ranked[0]["label"].startswith("CC(C)CC1") is False  # first entry is never the reference itself
    assert sim["pairs_most_similar_first"][0]["tanimoto"] > 0.3
    sub = await server.run_chem_analysis([ASPIRIN, IBUPROFEN, CAFFEINE], "substructure", pattern="C(=O)[OH]")
    hits = {r["label"]: r["contains_pattern"] for r in sub["results"]}
    assert list(hits.values()) == [True, True, False]
    drawn = await server.run_chem_analysis([ASPIRIN], "draw", pattern="c1ccccc1")
    assert drawn["images"][0]["svg"].startswith("<?xml")
