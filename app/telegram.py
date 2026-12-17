import logging

import httpx

from app import config
from app.db import Database

logger = logging.getLogger("wardmd.telegram")


class TelegramError(RuntimeError):
    pass


def split_message(text: str, limit: int = 3900) -> list[str]:
    chunks = []
    remaining = text.strip()
    while len(remaining) > limit:
        split_at = remaining.rfind("\n", 0, limit)
        if split_at < limit // 2:
            split_at = remaining.rfind(" ", 0, limit)
        if split_at < limit // 2:
            split_at = limit
        chunks.append(remaining[:split_at].strip())
        remaining = remaining[split_at:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


class TelegramSender:
    def __init__(self, db: Database):
        self.db = db

    async def _api(self, client: httpx.AsyncClient, method: str, **kwargs) -> httpx.Response:
        if not config.TELEGRAM_BOT_TOKEN:
            raise TelegramError("Токен Telegram-бота не настроен")
        return await client.post(f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/{method}", **kwargs)

    async def discover_chat(self) -> str:
        if config.TELEGRAM_CHAT_ID:
            return config.TELEGRAM_CHAT_ID
        saved = self.db.get_setting("telegram_chat_id")
        if saved:
            return saved
        async with httpx.AsyncClient(timeout=25) as client:
            response = await self._api(client, "getUpdates", json={"offset": -100, "timeout": 0})
            data = response.json()
        if not data.get("ok"):
            raise TelegramError(data.get("description", "Telegram API вернул ошибку"))
        candidates = []
        for update in data.get("result", []):
            message = update.get("message") or update.get("edited_message") or {}
            chat = message.get("chat") or {}
            if chat.get("type") == "private" and chat.get("id") is not None:
                candidates.append((update.get("update_id", 0), str(chat["id"])))
        if not candidates:
            raise TelegramError("Откройте @WrdMD_bot и нажмите Start, затем повторите отправку")
        chat_id = sorted(candidates)[-1][1]
        self.db.set_setting("telegram_chat_id", chat_id)
        return chat_id

    async def status(self) -> dict:
        if not config.TELEGRAM_BOT_TOKEN:
            return {"configured": False, "chat_ready": False, "bot_url": config.TELEGRAM_BOT_URL}
        chat_id = config.TELEGRAM_CHAT_ID or self.db.get_setting("telegram_chat_id")
        return {"configured": True, "chat_ready": bool(chat_id), "bot_url": config.TELEGRAM_BOT_URL}

    async def send_digest(self, markdown: str) -> int:
        chat_id = await self.discover_chat()
        chunks = split_message(markdown)
        sent = 0
        async with httpx.AsyncClient(timeout=35) as client:
            for index, chunk in enumerate(chunks, 1):
                prefix = f"WardMD · дайджест ({index}/{len(chunks)})\n\n" if len(chunks) > 1 else "WardMD · дайджест\n\n"
                response = await self._api(
                    client,
                    "sendMessage",
                    json={"chat_id": chat_id, "text": prefix + chunk, "disable_web_page_preview": True},
                )
                data = response.json()
                if not data.get("ok"):
                    raise TelegramError(data.get("description", f"Telegram вернул HTTP {response.status_code}"))
                sent += 1
        return sent
