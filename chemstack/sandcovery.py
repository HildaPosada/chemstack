"""Run ChemStack's fixed RDKit script inside a Sandcovery sandbox.

Sandcovery routes each sandbox to a provider (on the free allowance this is
an Amazon EC2 machine running Amazon Linux 2023 with Python 3.9) and destroys
it at its TTL even if this server goes away. ChemStack keeps one warm sandbox
and reuses it until shortly before it expires, so only the first call pays
the setup cost of installing RDKit.

Uses the REST API directly (https://www.sandcovery.com/openapi.json) so it
runs on Python 3.10, which the Sandcovery SDK does not support.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from .http import _redact

API = "https://www.sandcovery.com/api/v1"
SLUG = os.environ.get("CHEMSTACK_SANDBOX_SLUG", "sandcovery/2x4")
TTL_SECONDS = int(os.environ.get("CHEMSTACK_SANDBOX_TTL", "1800"))
REUSE_MARGIN_SECONDS = 120
JOB_SCRIPT = Path(__file__).parent / "sandbox_job" / "rdkit_job.py"
REMOTE_DIR = "/opt/chemstack"
REMOTE_SCRIPT = f"{REMOTE_DIR}/rdkit_job.py"

SETUP_STEPS = [
    # Amazon Linux ships Python 3.9 without pip, and RDKit's drawing code
    # needs the X rendering libraries even for SVG output.
    "command -v dnf >/dev/null && dnf install -y -q python3-pip libXrender libXext >/dev/null 2>&1 || "
    "(command -v apt-get >/dev/null && apt-get update -qq && apt-get install -y -qq python3-pip libxrender1 libxext6 >/dev/null 2>&1) || true; "
    "python3 -m pip --version",
    "python3 -m pip install -q --no-cache-dir --disable-pip-version-check rdkit 2>&1 | grep -v WARNING | tail -3; "
    "python3 -c 'import rdkit; print(rdkit.__version__)'",
]


class SandboxError(Exception):
    """Sandcovery refused a request or the sandbox command failed."""


def _parse_time(value: str | None) -> float | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


class SandcoveryRunner:
    def __init__(self, api_key: str | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self._api_key = api_key
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock: asyncio.Lock | None = None
        self.sandbox: dict[str, Any] | None = None
        self.setup_seconds: float | None = None

    @property
    def api_key(self) -> str:
        key = self._api_key or os.environ.get("SANDCOVERY_API_KEY", "").strip()
        if not key:
            raise SandboxError("SANDCOVERY_API_KEY is not set. Add it to .env or the server's secrets.")
        return key

    def _http(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._client, self._lock, self._loop = None, None, loop
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=API,
                transport=self._transport,
                timeout=httpx.Timeout(200.0, connect=20.0),
                headers={"Authorization": f"Bearer {self.api_key}", "User-Agent": "ChemStack/0.1"},
            )
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._client

    async def _call(self, method: str, path: str, **kwargs) -> httpx.Response:
        response = await self._http().request(method, path, **kwargs)
        if response.status_code >= 400:
            detail = _redact(response.text[:300], {"api_key": self.api_key})
            raise SandboxError(f"Sandcovery {method} {path.split('?')[0]} answered HTTP {response.status_code}: {detail}")
        return response

    def _usable(self) -> bool:
        sb = self.sandbox
        if not sb or sb.get("status") != "running":
            return False
        expires = _parse_time(sb.get("expires_at"))
        return expires is None or expires - time.time() > REUSE_MARGIN_SECONDS

    async def _exec(self, sandbox_id: str, command: str, timeout: int = 180) -> dict[str, Any]:
        r = await self._call("POST", f"/sandboxes/{sandbox_id}/exec", json={"command": command, "timeout_seconds": timeout})
        return r.json()

    async def _create(self) -> None:
        started = time.monotonic()
        r = await self._call(
            "POST",
            "/sandboxes",
            json={"slug": SLUG, "ttl_seconds": TTL_SECONDS},
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )
        sb = r.json()
        while sb.get("status") == "creating" and time.monotonic() - started < 180:
            await asyncio.sleep(2)
            sb = (await self._call("GET", f"/sandboxes/{sb['id']}")).json()
        if sb.get("status") != "running":
            raise SandboxError(f"Sandbox {sb.get('id')} did not start (status {sb.get('status')}).")

        try:
            for step in SETUP_STEPS:
                out = await self._exec(sb["id"], step, timeout=240)
                if out.get("exit_code") != 0:
                    raise SandboxError(f"Sandbox setup failed: {(out.get('stderr') or out.get('stdout') or '')[-300:]}")
            await self._call(
                "PUT",
                f"/sandboxes/{sb['id']}/files/content",
                params={"path": REMOTE_SCRIPT},
                content=JOB_SCRIPT.read_bytes(),
                headers={"Content-Type": "application/octet-stream"},
            )
        except Exception:
            await self._destroy(sb["id"])
            raise

        self.sandbox = sb
        self.setup_seconds = round(time.monotonic() - started, 1)

    async def _destroy(self, sandbox_id: str) -> None:
        try:
            await self._call("DELETE", f"/sandboxes/{sandbox_id}")
        except Exception:
            pass  # Sandcovery still destroys it at its TTL.

    async def ensure_sandbox(self) -> bool:
        """Return True when a new sandbox had to be created (a cold start)."""
        self._http()
        assert self._lock is not None
        async with self._lock:
            if self._usable():
                return False
            if self.sandbox:
                await self._destroy(self.sandbox["id"])
                self.sandbox = None
            await self._create()
            return True

    async def run_job(self, job: dict[str, Any]) -> dict[str, Any]:
        cold = await self.ensure_sandbox()
        sb = self.sandbox
        assert sb is not None
        job_path = f"/tmp/chemstack_job_{uuid.uuid4().hex}.json"
        started = time.monotonic()
        await self._call(
            "PUT",
            f"/sandboxes/{sb['id']}/files/content",
            params={"path": job_path},
            content=json.dumps(job).encode(),
            headers={"Content-Type": "application/octet-stream"},
        )
        out = await self._exec(sb["id"], f"python3 {REMOTE_SCRIPT} {job_path}; rm -f {job_path}", timeout=120)
        run_seconds = round(time.monotonic() - started, 1)
        if out.get("exit_code") != 0:
            raise SandboxError(f"Analysis failed in the sandbox: {(out.get('stderr') or '')[-400:]}")
        try:
            result = json.loads((out.get("stdout") or "").strip().splitlines()[-1])
        except (ValueError, IndexError) as exc:
            raise SandboxError(f"Could not read the sandbox output: {exc}") from exc

        cost = sb.get("cost") or {}
        result["sandbox"] = {
            "sandbox_id": sb["id"],
            "provider": sb.get("provider"),
            "size": f"{sb.get('vcpu')} vCPU, {round((sb.get('memory_mib') or 0) / 1024)} GiB",
            "cold_start": cold,
            "setup_seconds": self.setup_seconds if cold else 0,
            "run_seconds": run_seconds,
            "expires_at": sb.get("expires_at"),
            "hourly_cost_usd": round(cost.get("hourly_micro_usd", 0) / 1_000_000, 4) if cost else None,
            "isolation": "Ran in a Sandcovery sandbox, not on the ChemStack server. Only ChemStack's fixed RDKit script runs there; molecules are passed as data.",
        }
        return result

    async def shutdown(self) -> None:
        if self.sandbox:
            await self._destroy(self.sandbox["id"])
            self.sandbox = None


_runner: SandcoveryRunner | None = None


def get_runner() -> SandcoveryRunner:
    global _runner
    if _runner is None:
        _runner = SandcoveryRunner()
    return _runner


def set_runner(runner: SandcoveryRunner | None) -> None:
    global _runner
    _runner = runner
