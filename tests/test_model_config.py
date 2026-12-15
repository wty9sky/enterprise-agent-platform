from __future__ import annotations

from pathlib import Path

from app.model_config import ModelConfig, ModelConfigStore


def test_missing_file_returns_none(tmp_path: Path) -> None:
    store = ModelConfigStore(tmp_path / "platform.yaml")
    assert store.load() is None


def test_roundtrip_and_permissions(tmp_path: Path) -> None:
    store = ModelConfigStore(tmp_path / "platform.yaml")
    config = ModelConfig(
        provider="deepseek",
        name="deepseek-chat",
        base_url="https://api.deepseek.com",
        api_key="sk-test-1234567890",
    )
    store.save(config)
    loaded = store.load()
    assert loaded is not None
    assert loaded.configured
    assert loaded.api_key == "sk-test-1234567890"
    assert oct(store.path.stat().st_mode)[-3:] == "600"
    public = loaded.public()
    assert public["hasApiKey"] is True
    assert "sk-test-1234567890" not in str(public)


def test_incomplete_config_is_not_configured() -> None:
    config = ModelConfig(api_key="")
    assert not config.configured
    assert config.public()["configured"] is False


def test_bad_base_url_rejected() -> None:
    import pytest

    with pytest.raises(ValueError):
        ModelConfig(base_url="ftp://example.com")


def test_build_model_requires_and_accepts_config() -> None:
    import pytest

    from app.runtime.model import build_model

    with pytest.raises(ValueError):
        build_model(ModelConfig(api_key=""))
    model = build_model(
        ModelConfig(
            provider="deepseek",
            name="deepseek-chat",
            base_url="https://api.deepseek.com",
            api_key="sk-not-used",
        )
    )
    assert getattr(model, "model", "") == "deepseek-chat"
    openai_like = build_model(
        ModelConfig(
            provider="openai_compatible",
            name="qwen-plus",
            base_url="http://127.0.0.1:8000/v1",
            api_key="sk-local",
        )
    )
    assert getattr(openai_like, "model", "") == "qwen-plus"
