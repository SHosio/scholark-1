"""Shared HTTP utilities for Scholark-1 API clients."""

import asyncio
import os

import httpx
from typing import Any

USER_AGENT = "scholark-1/1.0 (academic-research-mcp)"

# Waits before the first and second retry of a rate-limited (HTTP 429) request.
RETRY_429_DELAYS = (1.0, 2.0)
# A Retry-After header longer than this is ignored in favour of the schedule.
MAX_RETRY_AFTER = 5.0


def contact_email(service_env: str) -> str:
    """Resolve the contact email for a service's polite pool.

    The service-specific variable (e.g. OPENALEX_EMAIL, CROSSREF_MAILTO,
    UNPAYWALL_EMAIL) wins; SCHOLARK_CONTACT_EMAIL is the shared fallback so
    users can set one email once. Read at call time, not import time, so
    .env loading order and tests behave predictably.
    """
    return os.environ.get(service_env) or os.environ.get("SCHOLARK_CONTACT_EMAIL", "")


def _retry_delay(response: Any, attempt: int) -> float:
    """Seconds to wait before retry number attempt (0-based) after a 429.

    Uses the Retry-After header when it is a number of seconds no larger than
    MAX_RETRY_AFTER, and the RETRY_429_DELAYS schedule otherwise.
    """
    try:
        value = response.headers.get("Retry-After")
    except Exception:
        value = None
    if isinstance(value, str):
        try:
            seconds = float(value.strip())
        except ValueError:
            seconds = None
        if seconds is not None and 0 <= seconds <= MAX_RETRY_AFTER:
            return seconds
    return RETRY_429_DELAYS[attempt]


async def _get_with_retry(client: httpx.AsyncClient, url: str, **kwargs: Any) -> Any:
    """GET url, retrying at most twice on HTTP 429. Raises HTTPStatusError as before."""
    attempt = 0
    while True:
        try:
            response = await client.get(url, **kwargs)
            response.raise_for_status()
            return response
        except httpx.HTTPStatusError as e:
            if e.response.status_code != 429 or attempt >= len(RETRY_429_DELAYS):
                raise
            await asyncio.sleep(_retry_delay(e.response, attempt))
            attempt += 1


async def make_request(
    url: str,
    headers: dict | None = None,
    params: dict | None = None,
    accept: str = "application/json",
) -> dict[str, Any] | None:
    """Make an HTTP GET request with error handling.

    Returns parsed JSON on success, None on connection/timeout failures.
    A 429 response is retried at most twice (see RETRY_429_DELAYS).
    Raises httpx.HTTPStatusError on HTTP error responses (4xx, 5xx)
    so callers can inspect status codes.
    """
    default_headers = {"User-Agent": USER_AGENT, "Accept": accept}
    if headers:
        default_headers.update(headers)

    async with httpx.AsyncClient() as client:
        try:
            response = await _get_with_retry(
                client, url, headers=default_headers, params=params, timeout=30.0
            )
            return response.json()
        except httpx.HTTPStatusError:
            raise
        except (httpx.HTTPError, ValueError):
            return None


async def make_request_text(
    url: str,
    headers: dict | None = None,
    params: dict | None = None,
    accept: str = "text/plain",
) -> str | None:
    """Make an HTTP GET request, return raw text. Used for BibTeX content negotiation.

    A 429 response is retried at most twice (see RETRY_429_DELAYS).
    Raises httpx.HTTPStatusError on HTTP error responses (4xx, 5xx).
    Returns None on connection/timeout failures.
    """
    default_headers = {"User-Agent": USER_AGENT, "Accept": accept}
    if headers:
        default_headers.update(headers)

    async with httpx.AsyncClient(follow_redirects=True) as client:
        try:
            response = await _get_with_retry(
                client, url, headers=default_headers, params=params, timeout=30.0
            )
            return response.text
        except httpx.HTTPStatusError:
            raise
        except (httpx.HTTPError, ValueError):
            return None
