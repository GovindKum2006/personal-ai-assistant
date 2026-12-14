"""Central configuration for the JARVIS Personal AI Assistant.

Loads environment variables safely from `.env` (if present) and defines
application-wide paths, voice settings, AI defaults, and safety policies.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - fallback if dotenv isn't installed yet
    load_dotenv = None


BASE_DIR: Path = Path(__file__).resolve().parent
DATABASE_DIR: Path = BASE_DIR / "database"
DATABASE_PATH: Path = DATABASE_DIR / "memory.db"
ASSETS_DIR: Path = BASE_DIR / "assets"
SCRIPTS_DIR: Path = BASE_DIR / "scripts"

# Ensure required directories exist at import time
DATABASE_DIR.mkdir(parents=True, exist_ok=True)
ASSETS_DIR.mkdir(parents=True, exist_ok=True)
SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)

if load_dotenv is not None:
    env_file = BASE_DIR / ".env"
    if env_file.exists():
        load_dotenv(dotenv_path=env_file, override=False)


def _get_env_float(name: str, default: float) -> float:
    """Safely parse a float environment variable."""
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _get_env_int(name: str, default: int) -> int:
    """Safely parse an integer environment variable."""
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class JarvisConfig:
    """Immutable runtime configuration for JARVIS."""

    assistant_name: str = "JARVIS"
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", "").strip())
    gemini_model: str = field(
        default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    )

    # Optional Free Backup AI Provider (e.g. Groq or OpenRouter free tier)
    backup_ai_api_key: str = field(
        default_factory=lambda: (
            os.getenv("BACKUP_AI_API_KEY", "").strip()
            or os.getenv("GROQ_API_KEY", "").strip()
            or os.getenv("OPENROUTER_API_KEY", "").strip()
        )
    )
    backup_ai_base_url: str = field(
        default_factory=lambda: (
            os.getenv("BACKUP_AI_BASE_URL", "").strip()
            or (
                "https://openrouter.ai/api/v1/chat/completions"
                if os.getenv("OPENROUTER_API_KEY", "").strip() and not os.getenv("BACKUP_AI_API_KEY", "").strip()
                else "https://api.groq.com/openai/v1/chat/completions"
            )
        )
    )
    backup_ai_model: str = field(
        default_factory=lambda: (
            os.getenv("BACKUP_AI_MODEL", "").strip()
            or (
                "meta-llama/llama-3.3-70b-instruct:free"
                if os.getenv("OPENROUTER_API_KEY", "").strip() and not os.getenv("BACKUP_AI_API_KEY", "").strip()
                else "llama-3.3-70b-versatile"
            )
        )
    )

    # Wake words (English + Hindi transliteration & Devanagari)
    wake_words: tuple[str, ...] = (
        "hey jarvis",
        "ok jarvis",
        "hi jarvis",
        "jarvis",
        "हे जार्विस",
        "जार्विस",
    )

    # Language settings: "auto", "en", or "hi"
    default_language: str = field(
        default_factory=lambda: os.getenv("JARVIS_LANGUAGE", "auto").strip().lower() or "auto"
    )

    # Speech synthesis settings
    voice_profile: str = field(
        default_factory=lambda: os.getenv("JARVIS_VOICE_PROFILE", "auto").strip().lower() or "auto"
    )
    voice_rate: int = field(default_factory=lambda: _get_env_int("JARVIS_VOICE_RATE", 175))
    voice_volume: float = field(default_factory=lambda: _get_env_float("JARVIS_VOICE_VOLUME", 1.0))

    # Speech recognition settings
    listen_timeout: float = 5.0
    phrase_time_limit: float = 12.0
    ambient_noise_duration: float = 0.6
    pause_threshold: float = 0.8

    # Memory & conversation settings (compact window to conserve free-tier tokens)
    max_history_messages: int = 6

    # Paths
    base_dir: Path = BASE_DIR
    database_path: Path = DATABASE_PATH
    assets_dir: Path = ASSETS_DIR
    scripts_dir: Path = SCRIPTS_DIR


def load_config() -> JarvisConfig:
    """Reload `.env` (if present) and return a fresh JarvisConfig instance."""
    if load_dotenv is not None:
        env_file = BASE_DIR / ".env"
        if env_file.exists():
            # Avoid overwriting a real environment variable with an unedited placeholder
            existing = os.getenv("GEMINI_API_KEY", "").strip()
            load_dotenv(dotenv_path=env_file, override=True)
            loaded = os.getenv("GEMINI_API_KEY", "").strip()
            if existing and existing != "your_gemini_api_key_here" and loaded in ("", "your_gemini_api_key_here"):
                os.environ["GEMINI_API_KEY"] = existing
    return JarvisConfig()
