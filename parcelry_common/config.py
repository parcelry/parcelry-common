"""Helpers for reading service configuration from the environment."""
import os

_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off", "")


class ConfigError(Exception):
    """A required setting is missing or has an invalid value."""


def env(name, default=None, required=False):
    """Return the environment variable ``name``.

    Empty strings count as unset. Raises ``ConfigError`` when ``required`` is
    true and there is no value.
    """
    value = os.environ.get(name)
    if value is None or value == "":
        if required:
            raise ConfigError("missing required environment variable %s" % name)
        return default
    return value


def env_int(name, default=None, required=False):
    value = env(name, required=required)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        raise ConfigError("%s must be an integer, got %r" % (name, value))


def env_bool(name, default=False):
    value = env(name)
    if value is None:
        return default
    value = value.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ConfigError("%s must be a boolean, got %r" % (name, value))
