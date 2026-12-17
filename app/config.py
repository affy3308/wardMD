import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


DATABASE_PATH = Path(os.getenv("DATABASE_PATH", str(DATA_DIR / "wardmd.db")))
if not DATABASE_PATH.is_absolute():
    DATABASE_PATH = BASE_DIR / DATABASE_PATH
DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

APP_PASSWORD = os.getenv("APP_PASSWORD", "wardmd-local")
SESSION_SECRET = os.getenv("SESSION_SECRET", "wardmd-local-session-secret-change-me")
COOKIE_SECURE = _bool("COOKIE_SECURE", False)
ARCHIVE_START = date.fromisoformat(os.getenv("ARCHIVE_START", "2026-01-01"))
FETCH_INTERVAL_HOURS = max(1, int(os.getenv("FETCH_INTERVAL_HOURS", "2")))
PARSER_DELAY_SECONDS = max(0.2, float(os.getenv("PARSER_DELAY_SECONDS", "0.8")))
BACKFILL_MAX_PAGES = max(1, int(os.getenv("BACKFILL_MAX_PAGES", "12")))
MOONSHOT_API_KEY = os.getenv("MOONSHOT_API_KEY", "")
MOONSHOT_BASE_URL = os.getenv("MOONSHOT_BASE_URL", "https://api.moonshot.ai/v1")
MOONSHOT_MODEL = os.getenv("MOONSHOT_MODEL", "kimi-k3.1-pro-highspeed")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
TELEGRAM_BOT_URL = os.getenv("TELEGRAM_BOT_URL", "https://t.me/WrdMD_bot")
WARDMD_URL = os.getenv("WARDMD_URL", "http://127.0.0.1:8001").rstrip("/")
