"""Configuration checks use temporary synthetic dotenv files only."""

import pytest

from app.config import load_settings


def test_defaults_without_dotenv_or_model():
    settings = load_settings(env_file=None, environ={})
    assert settings.model_api_key.get_secret_value() == ""
    assert settings.model_timeout_seconds == 30
    assert settings.vision_timeout_seconds == 60
    assert settings.request_deadline_seconds == 90
    assert settings.app_host == "127.0.0.1"
    assert settings.app_port == 8000


def test_environment_precedence_and_no_dotenv_writes(tmp_path):
    dotenv = tmp_path / ".env"
    content = b"MODEL_API_KEY=SYNTHETIC_ONLY\nAPP_PORT=8123\nVISION_MODEL=synthetic_model\n"
    dotenv.write_bytes(content)
    settings = load_settings(dotenv, {"MODEL_API_KEY": "", "PORT": "8124"})
    assert settings.model_api_key.get_secret_value() == ""
    assert settings.app_port == 8124
    assert settings.vision_model == "synthetic_model"
    assert dotenv.read_bytes() == content
    private_settings = load_settings(dotenv, {})
    assert "SYNTHETIC_ONLY" not in repr(private_settings)
    assert "SYNTHETIC_ONLY" not in str(private_settings.model_api_key)


@pytest.mark.parametrize("name,value", [
    ("VISION_TIMEOUT_SECONDS", "61"), ("VISION_TIMEOUT_SECONDS", "0"),
    ("MODEL_TIMEOUT_SECONDS", "60"), ("MODEL_TIMEOUT_SECONDS", "0"),
    ("MODEL_TIMEOUT_SECONDS", "nan"), ("MODEL_TIMEOUT_SECONDS", "inf"),
    ("REQUEST_DEADLINE_SECONDS", "91"), ("REQUEST_DEADLINE_SECONDS", "-1"),
    ("APP_PORT", "0"), ("APP_PORT", "65536"),
    ("MODEL_TIMEOUT_SECONDS", "SYNTHETIC_PRIVATE_CONFIG"),
])
def test_invalid_runtime_limits_are_rejected_without_echoing_values(name, value):
    with pytest.raises(ValueError) as caught:
        load_settings(env_file=None, environ={name: value})
    assert "SYNTHETIC_PRIVATE" not in str(caught.value)


def test_limits_can_be_lowered():
    settings = load_settings(env_file=None, environ={
        "MODEL_TIMEOUT_SECONDS": "20", "VISION_TIMEOUT_SECONDS": "45", "REQUEST_DEADLINE_SECONDS": "60",
    })
    assert settings.model_timeout_seconds == 20
    assert settings.vision_timeout_seconds == 45
    assert settings.request_deadline_seconds == 60
