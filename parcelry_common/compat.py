"""1.x-style helpers for services that have not moved to service tokens.

Everything here is deprecated and goes away in 3.0.
"""
from __future__ import annotations

import warnings
from typing import Any, Dict, Optional

import httpx

from parcelry_common.clients import _error_from_response
from parcelry_common.errors import ServiceError, ServiceUnavailable

__all__ = ["InternalClient", "ServiceError"]


class InternalClient:
    """Client authenticating with the static ``X-Internal-Token`` header.

    Same surface as ``parcelry_common.http.InternalClient`` from 1.x. Use
    :class:`parcelry_common.clients.InternalServiceClient` instead.
    """

    def __init__(self, base_url: str, token: str, timeout: float = 5,
                 transport: Optional[httpx.BaseTransport] = None):
        warnings.warn(
            "InternalClient and the X-Internal-Token header are deprecated, "
            "use parcelry_common.clients.InternalServiceClient",
            DeprecationWarning,
            stacklevel=2,
        )
        self.base_url = base_url.rstrip("/")
        self.token = token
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
        headers = {"X-Internal-Token": self.token, "Accept": "application/json"}
        try:
            resp = self._http.request(method.upper(), path, params=params, json=json, headers=headers)
        except httpx.TransportError as exc:
            raise ServiceUnavailable(repr(exc)) from exc
        if resp.status_code >= 400:
            raise _error_from_response(resp)
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    def close(self) -> None:
        self._http.close()
