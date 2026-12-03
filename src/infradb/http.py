"""HTTP requests to portals: retries, and failures that name the portal."""

from __future__ import annotations

from typing import Any

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from infradb import dvc
from infradb.errors import InfradbError
from infradb.settings import Portal


class PortalError(InfradbError):
    """A portal refused or failed a request. `status` is its HTTP status, when it answered."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def _is_transient(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)


USER_AGENT = {"User-Agent": "infradb"}


def keyless_client(timeout: float = 60) -> httpx.Client:
    """A client for hosts other than the portal's own, which must never be sent its key."""
    return httpx.Client(headers=USER_AGENT, timeout=timeout, follow_redirects=True)


def client_for(portal: Portal) -> httpx.Client:
    headers = dict(USER_AGENT)
    key = dvc.get_key(portal.name)
    if key:
        headers["Authorization"] = dvc.KEY_PREFIX + key
    return httpx.Client(base_url=portal.url, headers=headers, timeout=60, follow_redirects=True)


@retry(
    retry=retry_if_exception(_is_transient),
    stop=stop_after_attempt(4),
    wait=wait_exponential(multiplier=0.5, max=8),
    reraise=True,
)
def _get(client: httpx.Client, path: str, params: dict[str, Any] | None) -> httpx.Response:
    response = client.get(path, params=params)
    if response.status_code >= 500:
        response.raise_for_status()
    return response


def get(
    client: httpx.Client, portal: Portal, path: str, params: dict[str, Any] | None = None
) -> httpx.Response:
    """GET that retries timeouts and server errors, and explains refusals."""
    try:
        response = _get(client, path, params)
    except httpx.HTTPError as exc:
        raise PortalError(f"Portal '{portal.name}' could not be reached: {exc}") from exc
    status = response.status_code
    if status in (401, 403):
        raise PortalError(
            f"Portal '{portal.name}' refused the request ({status}). The API key is missing, "
            f"invalid or lacks access. Set one with: infradb keys set {portal.name}",
            status,
        )
    if status == 429:
        reset = response.headers.get("X-RateLimit-Reset", "an unknown time")
        raise PortalError(
            f"Portal '{portal.name}' request limit reached. It resets at {reset}.", status
        )
    if status >= 400:
        raise PortalError(f"Portal '{portal.name}' returned {status} for {path}.", status)
    return response


def get_json(
    client: httpx.Client, portal: Portal, path: str, params: dict[str, Any] | None = None
) -> Any:
    return get(client, portal, path, params).json()
