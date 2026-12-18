import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from html import escape

import httpx

from app import config
from app.db import Database

logger = logging.getLogger("wardmd.telegram")

PERIOD_LABELS = {"day": "24 часа", "week": "7 дней", "month": "30 дней", "all": "весь архив"}
SCOPE_LABELS = {"all": "все страны", "russia": "Россия", "international": "другие страны"}
TYPE_LABELS = {"all": "все типы", "industry": "индустрия и железо", "ux": "опыт и UX", "hobby": "ретро и хобби"}
TAG_LABELS = {
    "proptech_и_девелопмент": "PropTech и девелопмент",
    "умные_здания_и_BMS": "Умные здания и BMS",
    "эксплуатация_и_УК": "Эксплуатация и УК",
    "железо_и_датчики": "Железо и датчики",
    "протоколы_и_DIY": "Протоколы и DIY",
    "домофония_и_СКУД": "Домофония и СКУД",
    "приложения_ЖКХ": "Приложения ЖКХ",
    "бизнес_и_рынок": "Бизнес и рынок",
    "разное": "Разное",
    "ретро_и_хобби": "Ретро и хобби",
}
CONTENT_TYPES = ("industry", "ux", "hobby")
DEFAULT_PREFERENCES = {
    "period": "week",
    "tags": [],
    "scope": "all",
    "content_types": [],
    "content_type": "all",
    "auto": True,
}


class TelegramError(RuntimeError):
    pass


class TelegramHTTPClient:
    _last_working_proxy = ""

    def __init__(self, timeout: float):
        self.last_channel = "direct"
        self._preferred = 0
        self._proxy_urls = {}
        request_timeout = httpx.Timeout(timeout=timeout, connect=5.0)
        self._clients = [("direct", httpx.AsyncClient(timeout=request_timeout, trust_env=False))]
        for index, proxy_url in enumerate(config.telegram_proxy_urls(), 1):
            label = f"proxy-{index}"
            try:
                self._clients.append((
                    label,
                    httpx.AsyncClient(timeout=request_timeout, proxy=proxy_url, trust_env=False),
                ))
                self._proxy_urls[label] = proxy_url
            except Exception as exc:
                logger.error("Telegram proxy-%s could not be initialized: %s", index, type(exc).__name__)
        for index, (label, _) in enumerate(self._clients):
            if self._proxy_urls.get(label) == type(self)._last_working_proxy and label != "direct":
                self._preferred = index
                break

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        for _, client in self._clients:
            await client.aclose()

    async def post(self, url: str, **kwargs) -> httpx.Response:
        order = [self._preferred] + [index for index in range(len(self._clients)) if index != self._preferred]
        last_error = None
        for index in order:
            label, client = self._clients[index]
            try:
                response = await client.post(url, **kwargs)
                response.raise_for_status()
                self._preferred = index
                self.last_channel = label
                type(self)._last_working_proxy = self._proxy_urls.get(label, "")
                return response
            except Exception as exc:
                last_error = exc
                logger.debug("Telegram Bot API request through %s failed: %s", label, type(exc).__name__)
        raise last_error or RuntimeError("No Telegram request channels available")


def _inline_markdown_html(text: str) -> str:
    pattern = re.compile(r"(\*\*[^*]+\*\*|\[[^\]]+\]\(https?://[^\s)]+\))")
    parts = []
    cursor = 0
    for match in pattern.finditer(text):
        parts.append(escape(text[cursor:match.start()]))
        token = match.group(0)
        if token.startswith("**"):
            parts.append(f"<b>{escape(token[2:-2])}</b>")
        else:
            link = re.fullmatch(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", token)
            parts.append(
                f'<a href="{escape(link.group(2), quote=True)}">{escape(link.group(1))}</a>'
            )
        cursor = match.end()
    parts.append(escape(text[cursor:]))
    return "".join(parts)


def markdown_to_telegram_html(markdown: str) -> str:
    lines = []
    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        heading = re.match(r"^#{1,3}\s+(.+)$", line)
        bullet = re.match(r"^[-*+]\s+(.+)$", line)
        if heading:
            lines.append(f"<b>{escape(heading.group(1))}</b>")
        elif bullet:
            lines.append("• " + _inline_markdown_html(bullet.group(1)))
        else:
            lines.append(_inline_markdown_html(line))
    return "\n".join(lines).strip()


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


def normalize_preferences(value: dict | None = None) -> dict:
    value = value if isinstance(value, dict) else {}
    period = value.get("period") if value.get("period") in PERIOD_LABELS else DEFAULT_PREFERENCES["period"]
    scope = value.get("scope") if value.get("scope") in SCOPE_LABELS else DEFAULT_PREFERENCES["scope"]
    raw_content_types = value.get("content_types")
    if isinstance(raw_content_types, list):
        content_types = [
            item for item in dict.fromkeys(raw_content_types)
            if item in CONTENT_TYPES
        ]
    else:
        legacy_type = value.get("content_type")
        content_types = [legacy_type] if legacy_type in CONTENT_TYPES else []
    tags = [tag for tag in dict.fromkeys(value.get("tags") or []) if tag in TAG_LABELS]
    return {
        "period": period,
        "tags": tags,
        "scope": scope,
        "content_types": content_types,
        "content_type": content_types[0] if len(content_types) == 1 else "all",
        "auto": bool(value.get("auto", True)),
    }


def encode_web_preferences(preferences: dict) -> str:
    value = normalize_preferences(preferences)
    period = tuple(PERIOD_LABELS).index(value["period"])
    scope = tuple(SCOPE_LABELS).index(value["scope"])
    type_mask = sum(1 << CONTENT_TYPES.index(item) for item in value["content_types"])
    tag_mask = sum(1 << tuple(TAG_LABELS).index(item) for item in value["tags"])
    return f"web1_{period}_{scope}_{type_mask:x}_{tag_mask:x}_{int(value['auto'])}"


def decode_web_preferences(payload: str) -> dict:
    try:
        if len(payload) > 64:
            raise ValueError
        prefix, period, scope, types, tags, automatic = payload.split("_")
        if prefix != "web1":
            raise ValueError
        period_index = int(period)
        scope_index = int(scope)
        type_mask = int(types, 16)
        tag_mask = int(tags, 16)
        if not (
            0 <= period_index < len(PERIOD_LABELS)
            and 0 <= scope_index < len(SCOPE_LABELS)
            and 0 <= type_mask < (1 << len(CONTENT_TYPES))
            and 0 <= tag_mask < (1 << len(TAG_LABELS))
            and automatic in {"0", "1"}
        ):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("Некорректные настройки подписки") from None
    return normalize_preferences({
        "period": tuple(PERIOD_LABELS)[period_index],
        "scope": tuple(SCOPE_LABELS)[scope_index],
        "content_types": [item for index, item in enumerate(CONTENT_TYPES) if type_mask & (1 << index)],
        "tags": [item for index, item in enumerate(TAG_LABELS) if tag_mask & (1 << index)],
        "auto": automatic == "1",
    })


def settings_text(preferences: dict) -> str:
    preferences = normalize_preferences(preferences)
    topics = ", ".join(TAG_LABELS[tag] for tag in preferences["tags"]) if preferences["tags"] else "все темы"
    categories = ", ".join(TYPE_LABELS[item] for item in preferences["content_types"]) or TYPE_LABELS["all"]
    automatic = "включена" if preferences["auto"] else "выключена"
    return (
        "Настройки WardMD\n\n"
        f"Период: {PERIOD_LABELS[preferences['period']]}\n"
        f"Темы: {topics}\n"
        f"География: {SCOPE_LABELS[preferences['scope']]}\n"
        f"Категории: {categories}\n"
        f"Автоматическая рассылка после обновления источников: {automatic}.\n\n"
        "Выберите настройку или сформируйте дайджест. После него можно написать, например, «ссылки 1 3 5»."
    )


def _button(text: str, data: str) -> dict:
    return {"text": text, "callback_data": data}


def settings_keyboard(preferences: dict, menu: str = "root") -> dict:
    preferences = normalize_preferences(preferences)
    if menu == "period":
        rows = [[_button(label, f"period:{key}")] for key, label in PERIOD_LABELS.items()]
    elif menu == "scope":
        rows = [[_button(label, f"scope:{key}")] for key, label in SCOPE_LABELS.items()]
    elif menu == "type":
        rows = []
        for key in CONTENT_TYPES:
            selected = "✓ " if key in preferences["content_types"] else ""
            rows.append([_button(selected + TYPE_LABELS[key], f"type:{key}")])
        rows.append([_button("Все категории", "types:clear")])
    elif menu == "tags":
        rows = []
        for key, label in TAG_LABELS.items():
            selected = "✓ " if key in preferences["tags"] else ""
            rows.append([_button(selected + label, f"tag:{key}")])
        rows.append([_button("Все темы", "tags:clear")])
    else:
        automatic = "Выключить авторассылку" if preferences["auto"] else "Включить авторассылку"
        return {"inline_keyboard": [
            [_button("Период", "menu:period"), _button("Темы", "menu:tags")],
            [_button("География", "menu:scope"), _button("Категории", "menu:type")],
            [_button(automatic, "auto:toggle")],
            [_button("Сформировать дайджест", "digest:now")],
        ]}
    rows.append([_button("Назад к настройкам", "menu:root")])
    return {"inline_keyboard": rows}


class TelegramSender:
    def __init__(self, db: Database, digest_handler=None):
        self.db = db
        self.digest_handler = digest_handler
        self._update_offset = int(self.db.get_setting("telegram_update_offset", "0") or 0)
        self._updates_lock = asyncio.Lock()
        self._last_poll_error = ""
        self._last_poll_success_at = ""
        self._last_poll_channel = ""

    def _safe_error(self, error: Exception) -> str:
        message = str(error)
        if config.TELEGRAM_BOT_TOKEN:
            message = message.replace(config.TELEGRAM_BOT_TOKEN, "[redacted]")
        for proxy_url in config.telegram_proxy_urls():
            message = message.replace(proxy_url, "[redacted-proxy]")
        return f"{type(error).__name__}: {message}"[:500]

    async def _api(self, client: TelegramHTTPClient, method: str, **kwargs) -> httpx.Response:
        if not config.TELEGRAM_BOT_TOKEN:
            raise TelegramError("Токен Telegram-бота не настроен")
        return await client.post(f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/{method}", **kwargs)

    @staticmethod
    def _data(response: httpx.Response) -> dict:
        result = response.json()
        if not result.get("ok"):
            raise TelegramError(result.get("description", "Telegram API вернул ошибку"))
        return result

    def register_chat(self, chat_id: str) -> None:
        self.db.set_setting("telegram_chat_id", chat_id)
        try:
            saved = json.loads(self.db.get_setting("telegram_chat_ids", "[]"))
        except json.JSONDecodeError:
            saved = []
        chat_ids = [str(item) for item in saved] if isinstance(saved, list) else []
        if chat_id not in chat_ids:
            chat_ids.append(chat_id)
        self.db.set_setting("telegram_chat_ids", json.dumps(chat_ids))

    def chat_ids(self) -> list[str]:
        try:
            saved = json.loads(self.db.get_setting("telegram_chat_ids", "[]"))
        except json.JSONDecodeError:
            saved = []
        result = [str(item) for item in saved] if isinstance(saved, list) else []
        legacy = self.db.get_setting("telegram_chat_id")
        if legacy:
            result.append(legacy)
        if config.TELEGRAM_CHAT_ID:
            result.append(config.TELEGRAM_CHAT_ID)
        return list(dict.fromkeys(result))

    def preferences(self, chat_id: str) -> dict:
        try:
            value = json.loads(self.db.get_setting(f"telegram_prefs:{chat_id}", "{}"))
        except json.JSONDecodeError:
            value = {}
        return normalize_preferences(value if isinstance(value, dict) else {})

    def save_preferences(self, chat_id: str, preferences: dict) -> None:
        self.db.set_setting(f"telegram_prefs:{chat_id}", json.dumps(normalize_preferences(preferences), ensure_ascii=False))

    async def _show_settings(self, client: TelegramHTTPClient, chat_id: str, preferences: dict, menu: str = "root", message_id: int | None = None) -> None:
        payload = {
            "chat_id": chat_id,
            "text": settings_text(preferences),
            "reply_markup": settings_keyboard(preferences, menu),
            "disable_web_page_preview": True,
        }
        if message_id:
            payload["message_id"] = message_id
            response = await self._api(client, "editMessageText", json=payload)
        else:
            response = await self._api(client, "sendMessage", json=payload)
        self._data(response)

    async def poll_once(self, timeout: int = 0) -> None:
        async with self._updates_lock:
            payload = {"timeout": timeout, "allowed_updates": ["message", "callback_query"]}
            if self._update_offset:
                payload["offset"] = self._update_offset
            async with TelegramHTTPClient(timeout=timeout + 15) as client:
                response = await self._api(client, "getUpdates", json=payload)
                data = self._data(response)
                self._last_poll_error = ""
                self._last_poll_success_at = datetime.now(timezone.utc).isoformat()
                self._last_poll_channel = client.last_channel
                for update in data.get("result", []):
                    update_id = int(update.get("update_id", 0))
                    try:
                        if update.get("callback_query"):
                            await self._handle_callback(client, update["callback_query"])
                        elif update.get("message"):
                            await self._handle_message(client, update["message"])
                    except Exception as exc:
                        logger.warning("Telegram update %s failed: %s", update_id, exc)
                    if update_id >= self._update_offset:
                        self._update_offset = update_id + 1
                        self.db.set_setting("telegram_update_offset", str(self._update_offset))

    async def _handle_message(self, client: TelegramHTTPClient, message: dict) -> None:
        chat = message.get("chat") or {}
        if chat.get("type") != "private" or chat.get("id") is None:
            return
        chat_id = str(chat["id"])
        self.register_chat(chat_id)
        text = str(message.get("text") or "").strip()
        command = text.split(maxsplit=1)[0].split("@", 1)[0].lower() if text else ""
        if command in {"/start", "/settings"}:
            preferences = self.preferences(chat_id)
            argument = text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else ""
            if command == "/start" and argument.startswith("web1_"):
                try:
                    preferences = decode_web_preferences(argument)
                except ValueError:
                    logger.warning("Ignored invalid website preferences for chat %s", chat_id)
                else:
                    self.save_preferences(chat_id, preferences)
            await self._show_settings(client, chat_id, preferences)
        elif command == "/digest":
            await self.send_personal_digest(chat_id)
        elif command == "/help":
            await self._send_text(client, chat_id, "Команды: /settings — фильтры, /digest — дайджест. Для ссылок напишите «ссылки 1 3 5» по номерам из последнего дайджеста.")
        elif text:
            if not await self._send_requested_links(client, chat_id, text):
                await self._show_settings(client, chat_id, self.preferences(chat_id))

    async def _handle_callback(self, client: TelegramHTTPClient, callback: dict) -> None:
        message = callback.get("message") or {}
        chat = message.get("chat") or {}
        if chat.get("type") != "private" or chat.get("id") is None:
            return
        if callback.get("id"):
            await self._api(client, "answerCallbackQuery", json={"callback_query_id": callback["id"]})
        chat_id = str(chat["id"])
        self.register_chat(chat_id)
        preferences = self.preferences(chat_id)
        data = str(callback.get("data") or "")
        message_id = message.get("message_id")
        if data == "digest:now":
            await self.send_personal_digest(chat_id)
            return
        if data == "auto:toggle":
            preferences["auto"] = not preferences["auto"]
            self.save_preferences(chat_id, preferences)
            await self._show_settings(client, chat_id, preferences, message_id=message_id)
            return
        if data.startswith("menu:"):
            await self._show_settings(client, chat_id, preferences, data.split(":", 1)[1], message_id)
            return
        if data == "tags:clear":
            preferences["tags"] = []
        elif data == "types:clear":
            preferences["content_types"] = []
        elif data.startswith("tag:"):
            tag = data.split(":", 1)[1]
            if tag not in TAG_LABELS:
                return
            if tag in preferences["tags"]:
                preferences["tags"].remove(tag)
            else:
                preferences["tags"].append(tag)
        elif data.startswith("period:"):
            value = data.split(":", 1)[1]
            if value in PERIOD_LABELS:
                preferences["period"] = value
        elif data.startswith("scope:"):
            value = data.split(":", 1)[1]
            if value in SCOPE_LABELS:
                preferences["scope"] = value
        elif data.startswith("type:"):
            value = data.split(":", 1)[1]
            if value == "all":
                preferences["content_types"] = []
            elif value in CONTENT_TYPES:
                if value in preferences["content_types"]:
                    preferences["content_types"].remove(value)
                else:
                    preferences["content_types"].append(value)
            else:
                return
        else:
            return
        self.save_preferences(chat_id, preferences)
        if data.startswith(("tag:", "tags:")):
            menu = "tags"
        elif data.startswith(("type:", "types:")):
            menu = "type"
        else:
            menu = "root"
        await self._show_settings(client, chat_id, preferences, menu, message_id)

    async def _send_text(self, client: TelegramHTTPClient, chat_id: str, text: str) -> None:
        response = await self._api(client, "sendMessage", json={
            "chat_id": chat_id, "text": text, "disable_web_page_preview": True,
        })
        self._data(response)

    async def _send_html(self, client: TelegramHTTPClient, chat_id: str, text: str) -> None:
        response = await self._api(client, "sendMessage", json={
            "chat_id": chat_id, "text": text, "parse_mode": "HTML",
            "disable_web_page_preview": True,
        })
        self._data(response)

    async def _send_markdown(self, client: TelegramHTTPClient, chat_id: str, markdown: str, personalized: bool = False) -> int:
        chunks = split_message(markdown, 3000)
        sent = 0
        for index, chunk in enumerate(chunks, 1):
            heading = "WardMD · дайджест по вашим фильтрам" if personalized else "WardMD · дайджест"
            if len(chunks) > 1:
                heading += f" ({index}/{len(chunks)})"
            text = f"<b>{escape(heading)}</b>\n\n{markdown_to_telegram_html(chunk)}"
            await self._send_html(client, chat_id, text)
            sent += 1
        return sent

    async def send_personal_digest(self, chat_id: str, automatic: bool = False) -> int:
        if not self.digest_handler:
            raise TelegramError("Формирование дайджеста ещё не подключено")
        preferences = self.preferences(chat_id)
        try:
            digest = await self.digest_handler(send_telegram=False, preferences=preferences, store=False)
        except Exception as exc:
            logger.warning("Personal digest for chat %s failed: %s", chat_id, exc)
            if not automatic:
                async with TelegramHTTPClient(timeout=35) as client:
                    await self._send_text(client, chat_id, f"Не удалось сформировать дайджест: {exc}")
                return 0
            raise TelegramError(str(exc)) from exc
        article_ids = [int(item) for item in digest.get("article_ids", [])]
        if not article_ids:
            if not automatic:
                async with TelegramHTTPClient(timeout=35) as client:
                    await self._send_text(client, chat_id, "По выбранным фильтрам материалов нет. Измените период, темы или географию в /settings.")
            return 0
        fingerprint = json.dumps(article_ids)
        fingerprint_key = f"telegram_last_auto:{chat_id}"
        if automatic and self.db.get_setting(fingerprint_key) == fingerprint:
            return 0
        articles = {article["id"]: article for article in self.db.get_articles(article_ids)}
        ordered = [articles[item] for item in article_ids if item in articles]
        materials = "\n".join(
            f"{index}. {article.get('title_ru') or article['title']}" for index, article in enumerate(ordered, 1)
        )
        text = digest["markdown"] + "\n\n## Материалы\n" + materials + "\n\nНапишите «ссылки 1 3 5», чтобы получить нужные оригиналы."
        self.db.set_setting(f"telegram_digest_articles:{chat_id}", json.dumps([article["id"] for article in ordered]))
        async with TelegramHTTPClient(timeout=35) as client:
            sent = await self._send_markdown(client, chat_id, text, personalized=True)
        if automatic:
            self.db.set_setting(fingerprint_key, fingerprint)
        return sent

    async def _send_requested_links(self, client: TelegramHTTPClient, chat_id: str, text: str) -> bool:
        lowered = text.lower()
        numeric_only = re.fullmatch(r"[\d\s,;.–—-]+", text) is not None
        if not numeric_only and not re.search(r"ссыл|стать|материал|номер", lowered):
            return False
        numbers = [int(value) for value in re.findall(r"\d+", text)]
        if not numbers:
            return False
        try:
            article_ids = json.loads(self.db.get_setting(f"telegram_digest_articles:{chat_id}", "[]"))
        except json.JSONDecodeError:
            article_ids = []
        if not article_ids:
            await self._send_text(client, chat_id, "Сначала сформируйте дайджест командой /digest — затем запросите ссылки по номерам.")
            return True
        unique_numbers = list(dict.fromkeys(numbers))[:20]
        selected_ids = [article_ids[number - 1] for number in unique_numbers if 0 < number <= len(article_ids)]
        if not selected_ids:
            await self._send_text(client, chat_id, f"В последнем дайджесте {len(article_ids)} материалов. Укажите номера от 1 до {len(article_ids)}.")
            return True
        articles = {article["id"]: article for article in self.db.get_articles(selected_ids)}
        lines = []
        for number in unique_numbers:
            if not 0 < number <= len(article_ids):
                continue
            article = articles.get(article_ids[number - 1])
            if article:
                lines.append(f"{number}. {article.get('title_ru') or article['title']}\n{article['url']}")
        await self._send_text(client, chat_id, "\n\n".join(lines))
        return True

    async def send_automatic_digests(self) -> dict:
        result = {"chats": 0, "messages": 0, "errors": 0}
        for chat_id in self.chat_ids():
            preferences = self.preferences(chat_id)
            if not preferences["auto"]:
                continue
            try:
                sent = await self.send_personal_digest(chat_id, automatic=True)
                result["messages"] += sent
                if sent:
                    result["chats"] += 1
            except Exception as exc:
                result["errors"] += 1
                logger.warning("Automatic digest for chat %s failed: %s", chat_id, exc)
        return result

    async def poll_updates(self) -> None:
        while True:
            try:
                await self.poll_once(timeout=25)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._last_poll_error = self._safe_error(exc)
                logger.warning("Telegram polling failed: %s", self._last_poll_error)
                await asyncio.sleep(5)

    async def discover_chat(self) -> str:
        saved = self.chat_ids()
        if saved:
            return saved[0]
        await self.poll_once(timeout=0)
        saved = self.chat_ids()
        if saved:
            return saved[0]
        raise TelegramError("Откройте @WrdMD_bot и нажмите Start, затем повторите отправку")

    async def status(self) -> dict:
        if not config.TELEGRAM_BOT_TOKEN:
            return {"configured": False, "chat_ready": False, "bot_url": config.TELEGRAM_BOT_URL}
        return {
            "configured": True,
            "chat_ready": bool(self.chat_ids()),
            "bot_url": config.TELEGRAM_BOT_URL,
            "delivery": "long_polling",
            "poll_error": self._last_poll_error,
            "last_poll_success_at": self._last_poll_success_at,
            "poll_channel": self._last_poll_channel,
            "proxy_channels": len(config.telegram_proxy_urls()),
        }

    async def send_digest(self, markdown: str) -> int:
        chat_id = await self.discover_chat()
        async with TelegramHTTPClient(timeout=35) as client:
            return await self._send_markdown(client, chat_id, markdown)
