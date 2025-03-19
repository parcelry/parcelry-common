"""Exceptions raised by parcelry_common."""
from __future__ import annotations

from typing import Any, Optional


class ParcelryError(Exception):
    """Base class for every error raised by this library."""


class ConfigError(ParcelryError):
    """A required setting is missing or has an invalid value."""


class AuthError(ParcelryError):
    """A token is missing, malformed, expired or not meant for this service."""


class ServiceError(ParcelryError):
    """A call to another service failed.

    ``status`` is the HTTP status, ``code``/``message``/``details`` come from
    the platform error body ``{"error": {"code", "message", "details"}}``.
    """

    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.details = details

    @property
    def retryable(self) -> bool:
        return self.status == 0 or self.status >= 500


class ServiceUnavailable(ServiceError):
    """No response was received (connection refused, timeout, DNS, ...)."""

    def __init__(self, message: str):
        super().__init__(0, "unreachable", message)


class InsufficientStock(ServiceError):
    """inventory could not cover every line of a reservation.

    ``details`` is a list of ``{"sku", "requested", "available"}``.
    """

    def __init__(self, details: Optional[list] = None, message: str = "insufficient stock"):
        super().__init__(409, "insufficient_stock", message, details or [])


class DecodeError(ParcelryError, ValueError):
    """A message body is not a Parcelry event."""


class PublishError(ParcelryError):
    """An event could not be handed to the broker."""
