from __future__ import annotations

import json
from pathlib import Path

import pytest

from blazecode.config.settings import Provider, Settings, config_path


def _provider() -> Provider:
    return Provider("test", "https://example.test/v1", "none", ["model"])


def test_malformed_json_is_a_configuration_error(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSON"):
        Settings.load(path)


def test_missing_config_is_file_not_found(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="configuration not found"):
        Settings.load(tmp_path / "missing.json")


def test_unknown_provider_and_model_are_actionable(tmp_path: Path) -> None:
    settings = Settings("test", "model", providers=[_provider()])
    with pytest.raises(ValueError, match="is not configured"):
        settings.provider("nope")
    settings.default_model = "ghost"
    with pytest.raises(ValueError, match="/models"):
        settings.validate()


def test_missing_env_api_key_mentions_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MISSING_BLAZE_KEY", raising=False)
    provider = Provider(
        "test", "https://example.test/v1", "env:MISSING_BLAZE_KEY", ["model"]
    )
    with pytest.raises(ValueError, match="MISSING_BLAZE_KEY"):
        provider.resolved_api_key()


def test_config_home_respects_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BLAZECODE_HOME", str(tmp_path / "home"))
    assert config_path() == tmp_path / "home" / "config.json"


def test_save_round_trip_and_permissions(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    settings = Settings("test", "model", providers=[_provider()])
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.default_provider == "test"
    assert loaded.default_model == "model"
    assert path.stat().st_mode & 0o777 == 0o600


def test_invalid_approval_and_window_rejected() -> None:
    with pytest.raises(ValueError, match="approval_mode"):
        Settings("test", "model", "maybe", [_provider()]).validate()
    settings = Settings("test", "model", providers=[_provider()])
    settings.context_window = 0
    with pytest.raises(ValueError, match="context_window"):
        settings.validate()
    settings.context_window = 128_000
    settings.compaction_ratio = 0
    with pytest.raises(ValueError, match="compaction_ratio"):
        settings.validate()


def test_upsert_rolls_back_on_invalid_model() -> None:
    settings = Settings("test", "model", providers=[_provider()])
    with pytest.raises(ValueError):
        settings.upsert_provider(
            Provider("test", "https://example.test/v1", "none", ["only"]),
            "missing",
        )
    assert settings.default_model == "model"
    assert settings.provider().models == ["model"]