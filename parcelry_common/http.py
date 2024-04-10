"""HTTP client for calls to other Parcelry services."""
import logging
import time

import requests

log = logging.getLogger(__name__)

GET_ATTEMPTS = 3
BACKOFF_SECONDS = 0.2
RETRY_STATUSES = (502, 503, 504)


class ServiceError(Exception):
    """A call to another service failed.

    ``status`` is the HTTP status (0 when no response was received), ``code``
    and ``message`` come from the platform error body
    ``{"error": {"code": ..., "message": ...}}``.
    """

    def __init__(self, status, code, message):
        super(ServiceError, self).__init__("%s %s: %s" % (status, code, message))
        self.status = status
        self.code = code
        self.message = message

    @property
    def retryable(self):
        return self.status == 0 or self.status >= 500


def _error_from_response(resp):
    code = "http_%d" % resp.status_code
    message = resp.reason or ""
    try:
        error = resp.json().get("error") or {}
        code = error.get("code") or code
        message = error.get("message") or message
    except (ValueError, AttributeError):
        # not JSON, or not the platform error shape (e.g. an ingress 502 page)
        pass
    return ServiceError(resp.status_code, code, message)


class InternalClient(object):
    """Client for ``/internal/*`` endpoints authenticated with the shared token."""

    def __init__(self, base_url, token, timeout=5, session=None):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.session = session or requests.Session()

    def get(self, path, params=None):
        return self.request("GET", path, params=params)

    def post(self, path, json=None):
        return self.request("POST", path, json=json)

    def put(self, path, json=None):
        return self.request("PUT", path, json=json)

    def delete(self, path):
        return self.request("DELETE", path)

    def request(self, method, path, params=None, json=None):
        method = method.upper()
        url = self.base_url + path
        headers = {"X-Internal-Token": self.token, "Accept": "application/json"}
        # only GETs are safe to repeat
        attempts = GET_ATTEMPTS if method == "GET" else 1
        attempt = 0
        while True:
            attempt += 1
            try:
                resp = self.session.request(
                    method, url, params=params, json=json, headers=headers, timeout=self.timeout
                )
            except requests.RequestException as exc:
                if attempt < attempts:
                    log.warning("%s %s failed (%s), retrying", method, url, exc)
                    time.sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
                    continue
                raise ServiceError(0, "unreachable", str(exc))
            if resp.status_code in RETRY_STATUSES and attempt < attempts:
                log.warning("%s %s returned %s, retrying", method, url, resp.status_code)
                time.sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
                continue
            return self._handle(resp)

    def _handle(self, resp):
        if resp.status_code >= 400:
            raise _error_from_response(resp)
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    def close(self):
        self.session.close()


class CoreClient(InternalClient):
    """core-api internal endpoints."""

    def get_customer(self, customer_id):
        return self.get("/internal/customers/%s" % customer_id)

    def get_order(self, order_id):
        return self.get("/internal/orders/%s" % order_id)
