"""
config/settings.py
==================
Centralized configuration for the Enterprise SAP AI Copilot.

This module replaces scattered os.getenv calls with a strongly-typed
Pydantic BaseSettings class. It automatically loads from the .env file.
"""

from __future__ import annotations

import pathlib
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Global configuration. Attributes are automatically populated from the
    environment or a .env file.
    """

    # --- System ---
    ENVIRONMENT: Literal["development", "production", "testing"] = "development"
    LOG_LEVEL: str = "INFO"

    # --- Database ---
    DATABASE_URL: str = "sqlite:///copilot.db"

    # --- LLM Defaults ---
    LLM_PROVIDER: str = "gemini"
    DEFAULT_MODEL: str = "gemini-2.5-flash"

    # --- API Keys ---
    GEMINI_API_KEY: str = ""
    GROQ_API_KEY: str = ""
    OPENROUTER_API_KEY: str = ""
    OPENAI_API_KEY: str = ""
    ANTHROPIC_API_KEY: str = ""

    # --- SAP Integration ---
    SAP_HOST: str = ""
    SAP_USERNAME: str = ""
    SAP_PASSWORD: str = ""
    SAP_CLIENT: str = "100"
    SAP_VERIFY_SSL: bool = True
    SAP_TIMEOUT: int = 60
    SAP_BASE_URL: str = ""
    SAP_ODATA_BASE: str = ""

    model_config = SettingsConfigDict(
        # Load from .env in the project root
        env_file=str(pathlib.Path(__file__).parent.parent / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",  # Ignore env vars we don't care about
    )


# Instantiate a singleton to be imported across the app
settings = Settings()
