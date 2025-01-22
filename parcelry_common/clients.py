"""HTTP clients for the ``/internal/*`` endpoints of other services."""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

import httpx

from parcelry_common.auth import mint_service_token
from parcelry_common.errors import ServiceError, ServiceUnavailable

log = logging.getLogger(__name__)

GET_ATTEMPTS = 3
BACKOFF_SECONDS = 0.2
RETRY_STATUSES = (502, 503, 504)
TOKEN_TTL = 120


def _error_from_response(resp: httpx.Response) -> ServiceError:
    code = f"http_{resp.status_code}"
    message = resp.reason_phrase or ""
    details = None
    try:
        error = resp.json().get("error") or {}
        code = error.get("code") or code
        message = error.get("message") or message
        details = error.get("details")
    except (ValueError, AttributeError):
        # not JSON, or not the platform error shape (e.g. an ingress 502 page)
        pass
    return ServiceError(resp.status_code, code, message, details)


class InternalServiceClient:
    """Calls ``target`` on behalf of ``service_name``.

    Every request carries a freshly minted service token. GETs are retried on
    connection errors and 502/503/504; other methods are sent once.
    """

    def __init__(
        self,
        base_url: str,
        service_name: str,
        target: str,
        secret: str,
        timeout: float = 5,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.service_name = service_name
        self.target = target
        self._secret = secret
        self._http = httpx.Client(base_url=self.base_url, timeout=timeout, transport=transport)

    def get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        return self.request("GET", path, params=params)

    def post(self, path: str, json: Any = None) -> Any:
        return self.request("POST", path, json=json)

    def put(self, path: str, json: Any = None) -> Any:
        return self.request("PUT", path, json=json)

    def delete(self, path: str) -> Any:
        return self.request("DELETE", path)

    def request(self, method: str, path: str, params: Optional[Dict[str, Any]] = None, json: Any = None) -> Any:
        method = method.upper()
        attempts = GET_ATTEMPTS if method == "GET" else 1
        attempt = 0
        while True:
            attempt += 1
            token = mint_service_token(self._secret, self.service_name, self.target, ttl=TOKEN_TTL)
            headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
            try:
                resp = self._http.request(method, path, params=params, json=json, headers=headers)
            except httpx.TransportError as exc:
                if attempt < attempts:
                    log.warning("%s %s%s failed (%s), retrying", method, self.base_url, path, exc)
                    time.sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
                    continue
                raise ServiceUnavailable(f"{self.target}: {exc!r}") from exc
            if resp.status_code in RETRY_STATUSES and attempt < attempts:
                log.warning("%s %s%s returned %s, retrying", method, self.base_url, path, resp.status_code)
                time.sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
                continue
            if resp.status_code >= 400:
                raise _error_from_response(resp)
            if resp.status_code == 204 or not resp.content:
                return None
            return resp.json()

    def close(self) -> None:
        self._http.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()
