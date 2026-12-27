"""Server-only configuration. Loading settings never creates a model client."""

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Mapping

from dotenv import dotenv_values
from pydantic import SecretStr


ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    model_base_url: str = field(default="", repr=False)
    model_api_key: SecretStr = field(default_factory=lambda: SecretStr(""), repr=False)
    vision_model: str = ""
    text_model: str = ""
    model_timeout_seconds: float = 30  # Text calls retain the existing setting.
    vision_timeout_seconds: float = 60
    request_deadline_seconds: float = 90
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    model_request_limit: int | None = None

    def __post_init__(self):
        if not 0 < self.vision_timeout_seconds <= 60:
            raise ValueError("VISION_TIMEOUT_SECONDS must be in (0, 60].")
        if not 0 < self.model_timeout_seconds <= 30:
            raise ValueError("MODEL_TIMEOUT_SECONDS must be in (0, 30].")
        if not 0 < self.request_deadline_seconds <= 90:
            raise ValueError("REQUEST_DEADLINE_SECONDS must be in (0, 90].")
        if self.model_request_limit is not None and self.model_request_limit < 0:
            raise ValueError("MODEL_REQUEST_LIMIT must be non-negative.")
        if not 1 <= self.app_port <= 65535:
            raise ValueError("APP_PORT / PORT must be in [1, 65535].")


def load_settings(
    env_file: Path | None = ROOT / ".env",
    environ: Mapping[str, str] | None = None,
) -> Settings:
    # Process environment takes precedence, including intentionally empty keys.
    # No interpolation, mutation of os.environ, or writes to the private file.
    values = dict(dotenv_values(env_file, interpolate=False)) if env_file else {}
    values.update(os.environ if environ is None else environ)

    def number(name, default, cast):
        try:
            return cast(values.get(name, str(default)))
        except (TypeError, ValueError):
            raise ValueError(f"{name} must be a valid number.") from None

    port_name = "PORT" if values.get("PORT") else "APP_PORT"
    return Settings(
        model_base_url=values.get("MODEL_BASE_URL") or "",
        model_api_key=SecretStr(values.get("MODEL_API_KEY") or ""),
        vision_model=values.get("VISION_MODEL") or "",
        text_model=values.get("TEXT_MODEL") or "",
        model_timeout_seconds=number("MODEL_TIMEOUT_SECONDS", 30, float),
        vision_timeout_seconds=number("VISION_TIMEOUT_SECONDS", 60, float),
        request_deadline_seconds=number("REQUEST_DEADLINE_SECONDS", 90, float),
        app_host=values.get("APP_HOST") or "127.0.0.1",
        app_port=number(port_name, 8000, int),
        model_request_limit=(number("MODEL_REQUEST_LIMIT", 0, int)
                             if "MODEL_REQUEST_LIMIT" in values else None),
    )
