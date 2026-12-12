"""Configuration loader and .env manager."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv, set_key

BASE_DIR = Path(__file__).resolve().parent.parent
KNOWLEDGE_DIR = BASE_DIR / "knowledge"
DATA_DIR = BASE_DIR / "data"
ENV_PATH = BASE_DIR / ".env"
DB_PATH = DATA_DIR / "copilot.db"

KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)


@dataclass
class AppConfig:
    gemini_api_key: str
    gemini_model: str
    imap_host: str
    imap_port: int
    imap_user: str
    imap_password: str
    imap_folder: str
    telegram_bot_token: str
    telegram_allowed_user_ids: list[int]
    user_name: str
    company_name: str


def _parse_int_list(raw: str) -> list[int]:
    ids: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            ids.append(int(part))
    return ids


def load_config() -> AppConfig:
    """Load fresh configuration from .env and environment variables."""
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH, override=True, interpolate=False)
    else:
        load_dotenv(override=False, interpolate=False)

    raw_port = os.getenv("IMAP_PORT", "993").strip()
    try:
        imap_port = int(raw_port)
    except ValueError:
        imap_port = 993

    return AppConfig(
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash",
        imap_host=os.getenv("IMAP_HOST", "mail.hive-hash.com").strip(),
        imap_port=imap_port,
        imap_user=os.getenv("IMAP_USER", "").strip(),
        imap_password=os.getenv("IMAP_PASSWORD", "").strip(),
        imap_folder=os.getenv("IMAP_FOLDER", "INBOX").strip() or "INBOX",
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_allowed_user_ids=_parse_int_list(os.getenv("TELEGRAM_ALLOWED_USER_IDS", "")),
        user_name=os.getenv("USER_NAME", "Umer").strip() or "Umer",
        company_name=os.getenv("COMPANY_NAME", "Hive-Hash").strip() or "Hive-Hash",
    )


def save_env_values(updates: dict[str, str]) -> None:
    """Persist updated configuration keys to the local .env file."""
    if not ENV_PATH.exists():
        example = BASE_DIR / ".env.example"
        if example.exists():
            ENV_PATH.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            ENV_PATH.write_text("", encoding="utf-8")

    for key, value in updates.items():
        set_key(str(ENV_PATH), key, value)
        os.environ[key] = value
