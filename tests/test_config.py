import pytest

from parcelry_common import config


def test_env_returns_value(monkeypatch):
    monkeypatch.setenv("PCL_TEST", "abc")
    assert config.env("PCL_TEST") == "abc"


def test_env_default_and_required(monkeypatch):
    monkeypatch.delenv("PCL_TEST", raising=False)
    assert config.env("PCL_TEST", "fallback") == "fallback"
    with pytest.raises(config.ConfigError):
        config.env("PCL_TEST", required=True)


def test_empty_string_counts_as_unset(monkeypatch):
    monkeypatch.setenv("PCL_TEST", "")
    assert config.env("PCL_TEST", "fallback") == "fallback"


def test_env_int(monkeypatch):
    monkeypatch.setenv("PCL_TEST", "42")
    assert config.env_int("PCL_TEST") == 42
    monkeypatch.setenv("PCL_TEST", "forty-two")
    with pytest.raises(config.ConfigError):
        config.env_int("PCL_TEST")
    monkeypatch.delenv("PCL_TEST")
    assert config.env_int("PCL_TEST", 7) == 7


@pytest.mark.parametrize("raw,expected", [("1", True), ("TRUE", True), ("off", False), ("no", False)])
def test_env_bool(monkeypatch, raw, expected):
    monkeypatch.setenv("PCL_TEST", raw)
    assert config.env_bool("PCL_TEST") is expected


def test_env_bool_invalid(monkeypatch):
    monkeypatch.setenv("PCL_TEST", "maybe")
    with pytest.raises(config.ConfigError):
        config.env_bool("PCL_TEST")
