"""Deprecated alias of :mod:`parcelry_common.settings`."""
import warnings

from parcelry_common.settings import ConfigError, env, env_bool, env_int  # noqa: F401

warnings.warn(
    "parcelry_common.config is deprecated, import parcelry_common.settings instead",
    DeprecationWarning,
    stacklevel=2,
)
