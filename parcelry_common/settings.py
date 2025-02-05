"""Helpers for reading service configuration from the environment."""
from __future__ import annotations

import os
from typing import List, Optional

from parcelry_common.errors import ConfigError

__all__ = ["ConfigError", "env", "env_int", "env_float", "env_bool", "env_list"]

_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off")


def env(name: str, default: Optional[str] = None, required: bool = False) -> Optional[str]:
    """Return the environment variable ``name``; empty strings count as unset."""
    value = os.environ.get(name)
    if value is None or value == "":
        if required:
            raise ConfigError(f"missing required environment variable {name}")
        return default
    return value


def env_int(name: str, default: Optional[int] = None, required: bool = False) -> Optional[int]:
    value = env(name, required=required)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        raise ConfigError(f"{name} must be an integer, got {value!r}") from None


def env_float(name: str, default: Optional[float] = None, required: bool = False) -> Optional[float]:
    value = env(name, required=required)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {value!r}") from None


def env_bool(name: str, default: bool = False) -> bool:
    value = env(name)
    if value is None:
        return default
    value = value.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ConfigError(f"{name} must be a boolean, got {value!r}")


def env_list(name: str, default: Optional[List[str]] = None, sep: str = ",") -> List[str]:
    value = env(name)
    if value is None:
        return list(default or [])
    return [item.strip() for item in value.split(sep) if item.strip()]
