import os
import re
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _proxy_urls() -> list[str]:
    values = []
    for item in os.getenv("PARSER_PROXY_URLS", "").split(","):
        item = item.strip()
        if item and item not in values:
            values.append(item)
    dpi_endpoint = os.getenv("PARSER_DPI_PROXY_URL", "").strip()
    if dpi_endpoint and dpi_endpoint not in values:
        values.append(dpi_endpoint)
    return values


DATABASE_PATH = Path(os.getenv("DATABASE_PATH", str(DATA_DIR / "wardmd.db")))
if not DATABASE_PATH.is_absolute():
    DATABASE_PATH = BASE_DIR / DATABASE_PATH
DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

PUBLIC_ACCESS = _bool("PUBLIC_ACCESS", True)
APP_PASSWORD = os.getenv("APP_PASSWORD", "wardmd-local")
SESSION_SECRET = os.getenv("SESSION_SECRET", "wardmd-local-session-secret-change-me")
COOKIE_SECURE = _bool("COOKIE_SECURE", False)
ARCHIVE_START = date.fromisoformat(os.getenv("ARCHIVE_START", "2026-01-01"))
FETCH_INTERVAL_HOURS = max(1, int(os.getenv("FETCH_INTERVAL_HOURS", "2")))
COMMENT_FETCH_INTERVAL_HOURS = max(1, int(os.getenv("COMMENT_FETCH_INTERVAL_HOURS", "6")))
COMMENT_BATCH_SIZE = max(1, min(100, int(os.getenv("COMMENT_BATCH_SIZE", "30"))))
COMMENT_LIMIT = max(1, min(10, int(os.getenv("COMMENT_LIMIT", "10"))))
PARSER_DELAY_SECONDS = max(0.0, float(os.getenv("PARSER_DELAY_SECONDS", "0.8")))
HTML_ARTICLE_ENRICH_LIMIT = max(0, min(20, int(os.getenv("HTML_ARTICLE_ENRICH_LIMIT", "6"))))
BACKFILL_MAX_PAGES = max(1, int(os.getenv("BACKFILL_MAX_PAGES", "12")))
PARSER_PROXY_URLS = _proxy_urls()
TELEGRAM_RSS_BRIDGE_URL = os.getenv("TELEGRAM_RSS_BRIDGE_URL", "https://rss-bridge.org/bridge01/").strip()
MOONSHOT_API_KEY = os.getenv("MOONSHOT_API_KEY", "")
MOONSHOT_BASE_URL = os.getenv("MOONSHOT_BASE_URL", "https://api.moonshot.ai/v1")
MOONSHOT_MODEL = os.getenv("MOONSHOT_MODEL", "kimi-k2.6")
TRANSLATION_BATCH_SIZE = max(1, min(50, int(os.getenv("TRANSLATION_BATCH_SIZE", "3"))))
TRANSLATION_CONCURRENCY = max(1, min(8, int(os.getenv("TRANSLATION_CONCURRENCY", "1"))))
TRANSLATION_CONTENT_CHARS = max(2000, min(30000, int(os.getenv("TRANSLATION_CONTENT_CHARS", "3000"))))
FREE_TRANSLATION_URL = os.getenv("FREE_TRANSLATION_URL", "https://translate.google.com/translate_a/single")
FREE_TRANSLATION_CHUNK_CHARS = max(500, min(4000, int(os.getenv("FREE_TRANSLATION_CHUNK_CHARS", "1800"))))
FREE_TRANSLATION_DELAY_SECONDS = max(0.0, min(2.0, float(os.getenv("FREE_TRANSLATION_DELAY_SECONDS", "0.15"))))
LOCAL_TRANSLATION_MODEL_DIR = Path(os.getenv("LOCAL_TRANSLATION_MODEL_DIR", str(DATA_DIR / "translation-model")))
if not LOCAL_TRANSLATION_MODEL_DIR.is_absolute():
    LOCAL_TRANSLATION_MODEL_DIR = BASE_DIR / LOCAL_TRANSLATION_MODEL_DIR
DIGEST_ARTICLE_COUNT = max(4, min(20, int(os.getenv("DIGEST_ARTICLE_COUNT", "12"))))
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
TELEGRAM_BOT_URL = os.getenv("TELEGRAM_BOT_URL", "https://t.me/WrdMD_bot")
TELEGRAM_PROXY_FILE = os.getenv(
    "TELEGRAM_PROXY_FILE", "/opt/majordom-monitor/data/tg_proxies.txt",
).strip()
WARDMD_URL = os.getenv("WARDMD_URL", "http://127.0.0.1:8001").rstrip("/")


def telegram_proxy_urls() -> list[str]:
    values = list(PARSER_PROXY_URLS)
    if TELEGRAM_PROXY_FILE:
        path = Path(TELEGRAM_PROXY_FILE)
        if not path.is_absolute():
            path = BASE_DIR / path
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for line in lines:
            item = line.strip()
            if item and not item.startswith("#") and item not in values:
                values.append(item)
    return values


def safe_ai_error(error: Exception) -> str:
    text = str(error)
    if "insufficient balance" in text or "exceeded_current_quota_error" in text:
        return "Kimi API не ответил: аккаунт приостановлен из-за недостатка средств. Пополните баланс или проверьте тариф и платёжные данные."
    if MOONSHOT_API_KEY:
        text = text.replace(MOONSHOT_API_KEY, "[redacted]")
    text = re.sub(r"org-[A-Za-z0-9_-]+", "[redacted-org]", text)
    return re.sub(r"<ak-[^>]+>", "[redacted-key]", text)
