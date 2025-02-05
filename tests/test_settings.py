import importlib
import sys

import pytest

from parcelry_common import settings
from parcelry_common.errors import ConfigError


def test_env_default_and_required(monkeypatch):
    monkeypatch.setenv("PCL_TEST", "abc")
    assert settings.env("PCL_TEST") == "abc"
    monkeypatch.setenv("PCL_TEST", "")
    assert settings.env("PCL_TEST", "fallback") == "fallback"
    with pytest.raises(ConfigError):
        settings.env("PCL_TEST", required=True)


def test_env_int_and_float(monkeypatch):
    monkeypatch.setenv("PCL_TEST", "42")
    assert settings.env_int("PCL_TEST") == 42
    assert settings.env_float("PCL_TEST") == 42.0
    monkeypatch.setenv("PCL_TEST", "x")
    with pytest.raises(ConfigError):
        settings.env_int("PCL_TEST")
    with pytest.raises(ConfigError):
        settings.env_float("PCL_TEST")
    monkeypatch.delenv("PCL_TEST")
    assert settings.env_int("PCL_TEST", 7) == 7


@pytest.mark.parametrize("raw,expected", [("1", True), ("TRUE", True), ("off", False), ("no", False)])
def test_env_bool(monkeypatch, raw, expected):
    monkeypatch.setenv("PCL_TEST", raw)
    assert settings.env_bool("PCL_TEST") is expected


def test_env_bool_invalid(monkeypatch):
    monkeypatch.setenv("PCL_TEST", "maybe")
    with pytest.raises(ConfigError):
        settings.env_bool("PCL_TEST")


def test_env_list(monkeypatch):
    monkeypatch.setenv("PCL_TEST", "a, b,,c ")
    assert settings.env_list("PCL_TEST") == ["a", "b", "c"]
    monkeypatch.delenv("PCL_TEST")
    assert settings.env_list("PCL_TEST", ["x"]) == ["x"]


def test_config_module_still_importable_with_warning():
    sys.modules.pop("parcelry_common.config", None)
    with pytest.warns(DeprecationWarning):
        config = importlib.import_module("parcelry_common.config")
    assert config.env is settings.env
