import asyncio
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
        self._update_offset = int(self.db.get_setting("telegram_update_offset", "0") or 0)
        self._updates_lock = asyncio.Lock()

    async def _api(self, client: httpx.AsyncClient, method: str, **kwargs) -> httpx.Response:
        if not config.TELEGRAM_BOT_TOKEN:
            raise TelegramError("Токен Telegram-бота не настроен")
        return await client.post(f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/{method}", **kwargs)

    async def poll_once(self, timeout: int = 0) -> None:
        async with self._updates_lock:
            payload = {"timeout": timeout, "allowed_updates": ["message"]}
            if self._update_offset:
                payload["offset"] = self._update_offset
            async with httpx.AsyncClient(timeout=timeout + 15) as client:
                response = await self._api(client, "getUpdates", json=payload)
                data = response.json()
                if not data.get("ok"):
                    raise TelegramError(data.get("description", "Telegram API вернул ошибку"))
                for update in data.get("result", []):
                    update_id = int(update.get("update_id", 0))
                    message = update.get("message") or {}
                    chat = message.get("chat") or {}
                    text = str(message.get("text") or "").strip()
                    command = text.split(maxsplit=1)[0].split("@", 1)[0] if text else ""
                    if chat.get("type") == "private" and chat.get("id") is not None and command == "/start":
                        chat_id = str(chat["id"])
                        self.db.set_setting("telegram_chat_id", chat_id)
                        response = await self._api(
                            client,
                            "sendMessage",
                            json={
                                "chat_id": chat_id,
                                "text": "WardMD подключён. Сюда будут приходить дайджесты PropTech, умных зданий, СКУД и домофонии.",
                                "disable_web_page_preview": True,
                            },
                        )
                        result = response.json()
                        if not result.get("ok"):
                            raise TelegramError(result.get("description", "Не удалось отправить подтверждение"))
                    if update_id >= self._update_offset:
                        self._update_offset = update_id + 1
                        self.db.set_setting("telegram_update_offset", str(self._update_offset))

    async def poll_updates(self) -> None:
        while True:
            try:
                await self.poll_once(timeout=25)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                message = str(exc)
                if config.TELEGRAM_BOT_TOKEN:
                    message = message.replace(config.TELEGRAM_BOT_TOKEN, "[redacted]")
                logger.warning("Telegram polling failed: %s", message)
                await asyncio.sleep(5)

    async def discover_chat(self) -> str:
        if config.TELEGRAM_CHAT_ID:
            return config.TELEGRAM_CHAT_ID
        saved = self.db.get_setting("telegram_chat_id")
        if saved:
            return saved
        await self.poll_once(timeout=0)
        saved = self.db.get_setting("telegram_chat_id")
        if saved:
            return saved
        raise TelegramError("Откройте @WrdMD_bot и нажмите Start, затем повторите отправку")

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
