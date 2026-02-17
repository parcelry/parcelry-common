"""HTTP clients for the ``/internal/*`` endpoints of other services."""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, Iterable, List, Optional

import httpx

from parcelry_common.auth import mint_service_token
from parcelry_common.errors import InsufficientStock, ServiceError, ServiceUnavailable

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


class ServiceClient:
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


# Name used before 2.1; core-api still imports it in a few places.
InternalServiceClient = ServiceClient


def _csv(values: Iterable[str]) -> str:
    return ",".join(values)


class _TargetClient(ServiceClient):
    target_name = ""

    def __init__(self, base_url: str, service_name: str, secret: str, timeout: float = 5, **kwargs: Any):
        super().__init__(base_url, service_name, self.target_name, secret, timeout=timeout, **kwargs)


class InventoryClient(_TargetClient):
    target_name = "inventory"

    def reserve(
        self,
        order_id: str,
        customer_id: str,
        lines: List[Dict[str, Any]],
        preferred_warehouse: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Reserve stock for an order; ``lines`` is ``[{"sku", "quantity"}]``.

        Returns the reservation. Raises :class:`InsufficientStock` when no
        single warehouse can cover every line.
        """
        body: Dict[str, Any] = {"order_id": order_id, "customer_id": customer_id, "lines": lines}
        if preferred_warehouse:
            body["preferred_warehouse"] = preferred_warehouse
        try:
            return self.post("/internal/reservations", json=body)
        except ServiceError as exc:
            if exc.status == 409 and exc.code == "insufficient_stock":
                raise InsufficientStock(exc.details, exc.message) from None
            raise

    def release(self, reservation_id: str) -> None:
        """Release a reservation. Releasing twice is fine; a committed one raises 409."""
        self.delete(f"/internal/reservations/{reservation_id}")

    def availability(self, customer_id: str, skus: Iterable[str]) -> Dict[str, int]:
        """Return ``{sku: available}`` summed across warehouses."""
        skus = list(skus)
        if not skus:
            return {}
        result = self.get("/internal/availability", params={"customer_id": customer_id, "sku": _csv(skus)})
        found = {item["sku"]: item["available"] for item in result.get("items", [])}
        return {sku: found.get(sku, 0) for sku in skus}

    def get_skus(self, customer_id: str, skus: Iterable[str]) -> List[Dict[str, Any]]:
        """Return name, weight and dimensions for the SKUs inventory knows about."""
        skus = list(skus)
        if not skus:
            return []
        result = self.get("/internal/skus", params={"customer_id": customer_id, "sku": _csv(skus)})
        return result.get("items", [])


class ShippingClient(_TargetClient):
    target_name = "shipping"

    def list_shipments(self, order_id: str) -> List[Dict[str, Any]]:
        """Shipments of an order, in shipping's camelCase representation."""
        result = self.get("/internal/shipments", params={"order_id": order_id})
        return result.get("items", [])

    def quote_rate(
        self,
        customer_id: str,
        ship_to: Dict[str, Any],
        service_level: str,
        weight_grams: int,
    ) -> Dict[str, Any]:
        """Return ``{carrier, service, amount_cents, currency, estimated_days}``."""
        # TODO(PLAT-588): quoting is a read; make shipping accept GET so it gets the retry policy
        body = {
            "customer_id": customer_id,
            "ship_to": ship_to,
            "service_level": service_level,
            "weight_grams": weight_grams,
        }
        return self.post("/internal/rates/quote", json=body)


class CoreClient(_TargetClient):
    target_name = "core-api"

    def get_order(self, order_id: str) -> Dict[str, Any]:
        return self.get(f"/internal/orders/{order_id}")

    def get_customer(self, customer_id: str) -> Dict[str, Any]:
        return self.get(f"/internal/customers/{customer_id}")
