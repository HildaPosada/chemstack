"""Shared HTTP client with caching and polite rate limiting.

Every public database ChemStack calls has a request limit (PubChem asks for
about 5 requests per second, NCBI allows 3 without a key). This module keeps
one async client, spaces requests per host, and caches successful responses
in memory so a live demo never trips a limit.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

USER_AGENT = "ChemStack/0.1 (Agent Stack 48 hackathon; https://github.com/HildaPosada/chemstack)"

# Minimum seconds between requests to the same host.
MIN_INTERVAL = {
    "pubchem.ncbi.nlm.nih.gov": 0.25,
    "eutils.ncbi.nlm.nih.gov": 0.35,
    "rest.uniprot.org": 0.1,
}
DEFAULT_INTERVAL = 0.1
CACHE_TTL_SECONDS = 6 * 60 * 60


SECRET_PARAM_HINTS = ("key", "token", "secret", "password")


def _redact(text: str, *param_sets: dict[str, Any] | None) -> str:
    """Remove secret parameter values from text that may echo the request.

    NCBI, for example, repeats an invalid API key in its error body.
    """
    for params in param_sets:
        for name, value in (params or {}).items():
            if value and any(h in name.lower() for h in SECRET_PARAM_HINTS):
                text = text.replace(str(value), "[redacted]")
    return text


class UpstreamError(Exception):
    """A data source returned an error or could not be reached."""

    def __init__(self, message: str, status_code: int | None = None, url: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.url = url


class NotFound(UpstreamError):
    """The data source has no record for the query."""


class CachedClient:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, timeout: float = 20.0):
        self._transport = transport
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._cache: dict[tuple, tuple[float, Any]] = {}
        self._last_call: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _get_client(self) -> httpx.AsyncClient:
        # A connection pool belongs to the event loop that opened it. If the
        # loop has changed (a new asyncio.run, or a new test), start a fresh
        # pool and fresh locks instead of reusing dead connections.
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._client = None
            self._locks = {}
            self._loop = loop
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                transport=self._transport,
                timeout=self._timeout,
                headers={"User-Agent": USER_AGENT},
                follow_redirects=True,
            )
        return self._client

    async def _throttle(self, host: str) -> None:
        self._get_client()  # refreshes locks if the event loop changed
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            interval = MIN_INTERVAL.get(host, DEFAULT_INTERVAL)
            wait = self._last_call.get(host, 0.0) + interval - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call[host] = time.monotonic()

    async def get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        return await self._request("GET", url, params=params)

    async def post_json(self, url: str, data: dict[str, Any]) -> Any:
        return await self._request("POST", url, data=data)

    async def _request(self, method: str, url: str, params=None, data=None) -> Any:
        key = (method, url, tuple(sorted((params or {}).items())), tuple(sorted((data or {}).items())))
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_TTL_SECONDS:
            return hit[1]

        host = httpx.URL(url).host
        last_error: Exception | None = None
        for attempt in range(3):
            await self._throttle(host)
            try:
                response = await self._get_client().request(method, url, params=params, data=data)
            except httpx.HTTPError as exc:
                last_error = UpstreamError(f"Could not reach {host}: {exc}", url=url)
                await asyncio.sleep(0.5 * (attempt + 1))
                continue

            if response.status_code == 404:
                raise NotFound(f"No record found at {host}", status_code=404, url=url)
            if response.status_code in (429, 503):
                # PubChem answers 503 when it is busy; back off and retry.
                last_error = UpstreamError(f"{host} is busy (HTTP {response.status_code})", response.status_code, url)
                await asyncio.sleep(1.0 * (attempt + 1))
                continue
            if response.status_code >= 400:
                raise UpstreamError(
                    f"{host} returned HTTP {response.status_code}: {_redact(response.text[:200], params, data)}",
                    status_code=response.status_code,
                    url=url,
                )

            payload = response.json()
            self._cache[key] = (time.monotonic(), payload)
            return payload

        raise last_error or UpstreamError(f"Request to {host} failed", url=url)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()


_default_client: CachedClient | None = None


def get_client() -> CachedClient:
    global _default_client
    if _default_client is None:
        _default_client = CachedClient()
    return _default_client


def set_client(client: CachedClient) -> None:
    """Swap the shared client (used by tests to inject a mock transport)."""
    global _default_client
    _default_client = client
