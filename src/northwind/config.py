"""Settings from the environment (optionally a local .env file). Nothing secret lives in code."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def database_url() -> str | None:
    url = os.environ.get("DATABASE_URL", "").strip()
    return url or None


def embedding_model() -> str:
    return os.environ.get("EMBEDDING_MODEL", "text-embedding-3-small")


def make_llm():
    """Chat model chosen by LLM_PROVIDER / LLM_MODEL. Reasoning-style models reject
    `temperature`, so it is never set; tests judge tool order and DB state instead."""
    provider = os.environ.get("LLM_PROVIDER", "openai").lower()
    model = os.environ.get("LLM_MODEL", "")
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=model or "gpt-6-luna")
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model=model or "claude-haiku-5-5")
    raise ValueError(f"Unknown LLM_PROVIDER {provider!r} (use openai or anthropic)")
