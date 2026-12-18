import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from app import config
from app.db import Database
from app.telegram import (
    TelegramHTTPClient,
    TelegramSender,
    decode_web_preferences,
    encode_web_preferences,
    markdown_to_telegram_html,
    normalize_preferences,
    split_message,
)


class TelegramTests(unittest.TestCase):
    def test_long_digest_is_split_without_loss(self):
        text = "\n\n".join(f"Абзац {index} " + "текст " * 200 for index in range(12))
        chunks = split_message(text, 1000)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 1000 for chunk in chunks))
        for index in range(12):
            self.assertIn(f"Абзац {index}", "\n".join(chunks))

    def test_markdown_becomes_safe_html_with_clickable_links(self):
        result = markdown_to_telegram_html(
            "## Россия\n- **Событие.** Суть <без тегов>. [Читать](https://example.com/a?x=1&y=2)"
        )
        self.assertIn("<b>Россия</b>", result)
        self.assertIn("<b>Событие.</b>", result)
        self.assertIn("&lt;без тегов&gt;", result)
        self.assertIn('<a href="https://example.com/a?x=1&amp;y=2">Читать</a>', result)
        self.assertNotIn("##", result)

    def test_website_payload_round_trip_is_compact_and_supports_multiple_filters(self):
        expected = {
            "period": "month",
            "scope": "russia",
            "content_types": ["industry", "ux"],
            "tags": ["proptech_и_девелопмент", "домофония_и_СКУД"],
            "auto": False,
        }
        payload = encode_web_preferences(expected)
        self.assertLessEqual(len(payload), 64)
        self.assertRegex(payload, r"^web1_[0-3]_[0-2]_[0-9a-f]+_[0-9a-f]+_[01]$")
        decoded = decode_web_preferences(payload)
        for key, value in expected.items():
            self.assertEqual(decoded[key], value)
        with self.assertRaises(ValueError):
            decode_web_preferences("web1_9_0_0_0_1")

    def test_hobby_payload_is_supported_without_changing_legacy_bitmasks(self):
        legacy = decode_web_preferences("web1_2_1_3_0_0")
        self.assertEqual(legacy["content_types"], ["industry", "ux"])
        self.assertEqual(legacy["period"], "month")
        expected = {
            "period": "week", "scope": "all", "content_types": ["hobby"],
            "tags": ["ретро_и_хобби"], "auto": True,
        }
        decoded = decode_web_preferences(encode_web_preferences(expected))
        self.assertEqual(decoded["content_types"], ["hobby"])
        self.assertEqual(decoded["tags"], ["ретро_и_хобби"])

    def test_legacy_single_category_is_normalized(self):
        legacy = normalize_preferences({"content_type": "ux"})
        self.assertEqual(legacy["content_types"], ["ux"])
        self.assertEqual(legacy["content_type"], "ux")
        multiple = normalize_preferences({"content_types": ["industry", "ux"]})
        self.assertEqual(multiple["content_type"], "all")


class FakeHTTPClient:
    def __init__(self, error=None):
        self.error = error
        self.calls = []
        self.closed = False

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error:
            raise self.error
        return httpx.Response(200, request=httpx.Request("POST", url), json={"ok": True, "result": []})

    async def aclose(self):
        self.closed = True


class TelegramHTTPClientTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.previous_working_proxy = TelegramHTTPClient._last_working_proxy
        TelegramHTTPClient._last_working_proxy = ""

    async def asyncTearDown(self):
        TelegramHTTPClient._last_working_proxy = self.previous_working_proxy

    async def test_shared_proxy_file_is_reloaded_and_deduplicated(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "tg_proxies.txt"
            path.write_text(
                "# checked proxies\nsocks5://first.proxy.local:1080\nhttp://env.proxy.local:8080\n",
                encoding="utf-8",
            )
            with patch.object(config, "TELEGRAM_PROXY_FILE", str(path)), patch.object(
                config, "PARSER_PROXY_URLS", ["http://env.proxy.local:8080"],
            ):
                self.assertEqual(config.telegram_proxy_urls(), [
                    "http://env.proxy.local:8080", "socks5://first.proxy.local:1080",
                ])
                path.write_text("socks5://second.proxy.local:1080\n", encoding="utf-8")
                self.assertEqual(config.telegram_proxy_urls(), [
                    "http://env.proxy.local:8080", "socks5://second.proxy.local:1080",
                ])

    async def test_direct_failure_uses_proxy_and_remembers_working_channel(self):
        direct = FakeHTTPClient(httpx.ConnectError("blocked"))
        proxy = FakeHTTPClient()
        with patch("app.telegram.config.telegram_proxy_urls", return_value=["http://user:secret@proxy.local:8080"]), patch(
            "app.telegram.httpx.AsyncClient", side_effect=[direct, proxy],
        ):
            async with TelegramHTTPClient(timeout=1) as client:
                await client.post("https://api.telegram.org/bottest/getUpdates")
                await client.post("https://api.telegram.org/bottest/getUpdates")
                self.assertEqual(client.last_channel, "proxy-1")
        self.assertEqual(len(direct.calls), 1)
        self.assertEqual(len(proxy.calls), 2)
        self.assertTrue(direct.closed)
        self.assertTrue(proxy.closed)

    async def test_next_operation_prefers_cached_proxy_and_uses_short_connect_timeout(self):
        first_direct = FakeHTTPClient(httpx.ConnectError("blocked"))
        first_proxy = FakeHTTPClient()
        second_direct = FakeHTTPClient(httpx.ConnectError("blocked"))
        second_proxy = FakeHTTPClient()
        proxy_url = "http://proxy.local:8080"
        with patch("app.telegram.config.telegram_proxy_urls", return_value=[proxy_url]), patch(
            "app.telegram.httpx.AsyncClient",
            side_effect=[first_direct, first_proxy, second_direct, second_proxy],
        ) as factory:
            async with TelegramHTTPClient(timeout=40) as first:
                await first.post("https://api.telegram.org/bottest/getUpdates")
            async with TelegramHTTPClient(timeout=40) as second:
                await second.post("https://api.telegram.org/bottest/getUpdates")
                self.assertEqual(second.last_channel, "proxy-1")
        self.assertEqual(len(first_direct.calls), 1)
        self.assertEqual(len(first_proxy.calls), 1)
        self.assertEqual(second_direct.calls, [])
        self.assertEqual(len(second_proxy.calls), 1)
        self.assertEqual(TelegramHTTPClient._last_working_proxy, proxy_url)
        for call in factory.call_args_list:
            self.assertEqual(call.kwargs["timeout"].connect, 5.0)
            self.assertEqual(call.kwargs["timeout"].read, 40)

    async def test_direct_success_does_not_use_proxy(self):
        direct = FakeHTTPClient()
        proxy = FakeHTTPClient()
        with patch("app.telegram.config.telegram_proxy_urls", return_value=["http://proxy.local:8080"]), patch(
            "app.telegram.httpx.AsyncClient", side_effect=[direct, proxy],
        ):
            async with TelegramHTTPClient(timeout=1) as client:
                await client.post("https://api.telegram.org/bottest/getUpdates")
                self.assertEqual(client.last_channel, "direct")
        self.assertEqual(len(direct.calls), 1)
        self.assertEqual(proxy.calls, [])


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


class TelegramPollingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.previous_token = config.TELEGRAM_BOT_TOKEN
        self.previous_chat_id = config.TELEGRAM_CHAT_ID
        config.TELEGRAM_BOT_TOKEN = "test-token"
        config.TELEGRAM_CHAT_ID = ""
        self.db = Database(Path(self.temp.name) / "telegram.db")
        self.sender = TelegramSender(self.db)
        self.calls = []
        self.updates = []

        async def fake_api(client, method, **kwargs):
            self.calls.append((method, kwargs))
            if method == "getUpdates":
                return FakeResponse({"ok": True, "result": self.updates})
            return FakeResponse({"ok": True, "result": {"message_id": 1}})

        self.sender._api = fake_api

    async def asyncTearDown(self):
        config.TELEGRAM_BOT_TOKEN = self.previous_token
        config.TELEGRAM_CHAT_ID = self.previous_chat_id
        self.temp.cleanup()

    def save_articles(self):
        self.db.save_articles([
            {"url": f"https://example.com/{index}", "title": f"Материал {index}", "source": "Тест",
             "published_at": f"2026-12-1{index}T12:00:00+00:00", "summary": "Анонс", "content_text": "Текст",
             "content_type": "industry", "tags": []}
            for index in range(1, 4)
        ])
        return [item["id"] for item in self.db.recent_for_digest(4)]

    async def test_start_saves_chat_and_offers_inline_settings(self):
        self.updates = [{"update_id": 100, "message": {"text": "/start", "chat": {"id": 12345, "type": "private"}}}]
        await self.sender.poll_once(timeout=0)
        self.assertEqual(self.db.get_setting("telegram_chat_id"), "12345")
        self.assertEqual(self.db.get_setting("telegram_update_offset"), "101")
        status = await self.sender.status()
        self.assertTrue(status["chat_ready"])
        self.assertEqual(status["poll_error"], "")
        self.assertEqual(status["poll_channel"], "direct")
        self.assertTrue(status["last_poll_success_at"])
        sent = [kwargs for method, kwargs in self.calls if method == "sendMessage"]
        self.assertEqual(len(sent), 1)
        self.assertIn("Настройки WardMD", sent[0]["json"]["text"])
        self.assertIn("inline_keyboard", sent[0]["json"]["reply_markup"])
        self.assertEqual(await self.sender.discover_chat(), "12345")

    async def test_telegram_error_is_redacted(self):
        proxy_url = "http://user:proxy-secret@proxy.local:8080"
        with patch("app.telegram.config.telegram_proxy_urls", return_value=[proxy_url]):
            message = self.sender._safe_error(RuntimeError(f"request to bot test-token via {proxy_url} failed"))
        self.assertNotIn("test-token", message)
        self.assertNotIn("proxy-secret", message)
        self.assertIn("[redacted]", message)
        self.assertIn("[redacted-proxy]", message)

    async def test_start_applies_website_preferences(self):
        payload = encode_web_preferences({
            "period": "day",
            "scope": "international",
            "content_types": ["industry"],
            "tags": ["умные_здания_и_BMS", "железо_и_датчики"],
            "auto": True,
        })
        self.updates = [{"update_id": 100, "message": {
            "text": f"/start {payload}", "chat": {"id": 12345, "type": "private"},
        }}]
        await self.sender.poll_once(timeout=0)
        preferences = self.sender.preferences("12345")
        self.assertEqual(preferences["period"], "day")
        self.assertEqual(preferences["scope"], "international")
        self.assertEqual(preferences["content_types"], ["industry"])
        self.assertEqual(preferences["tags"], ["умные_здания_и_BMS", "железо_и_датчики"])
        sent = [kwargs for method, kwargs in self.calls if method == "sendMessage"]
        self.assertIn("Категории: индустрия и железо", sent[0]["json"]["text"])

    async def test_callbacks_change_period_topics_scope_and_multiple_categories(self):
        callbacks = [
            (100, "period:month"), (101, "tag:proptech_и_девелопмент"),
            (102, "tag:домофония_и_СКУД"), (103, "scope:russia"), (104, "type:ux"),
            (105, "type:industry"),
        ]
        self.updates = [{
            "update_id": update_id,
            "callback_query": {"id": str(update_id), "data": data, "message": {"message_id": 7, "chat": {"id": 12345, "type": "private"}}},
        } for update_id, data in callbacks]
        await self.sender.poll_once(timeout=0)
        preferences = self.sender.preferences("12345")
        self.assertEqual(preferences["period"], "month")
        self.assertEqual(preferences["tags"], ["proptech_и_девелопмент", "домофония_и_СКУД"])
        self.assertEqual(preferences["scope"], "russia")
        self.assertEqual(preferences["content_types"], ["ux", "industry"])
        self.assertEqual(preferences["content_type"], "all")
        self.assertEqual(len([method for method, _ in self.calls if method == "answerCallbackQuery"]), 6)

    async def test_digest_handler_gets_preferences_and_multiple_links_are_returned(self):
        article_ids = self.save_articles()
        self.sender.register_chat("12345")
        preferences = self.sender.preferences("12345")
        preferences["period"] = "month"
        self.sender.save_preferences("12345", preferences)
        received = []

        async def digest_handler(**kwargs):
            received.append(kwargs)
            return {"markdown": "## Россия\n- **Короткая выжимка.** Суть. [Читать](https://example.com/1)", "article_ids": article_ids}

        self.sender.digest_handler = digest_handler
        self.updates = [{"update_id": 100, "message": {"text": "/digest", "chat": {"id": 12345, "type": "private"}}}]
        await self.sender.poll_once(timeout=0)
        self.assertEqual(received[0]["preferences"]["period"], "month")
        self.assertFalse(received[0]["store"])
        self.assertEqual(json.loads(self.db.get_setting("telegram_digest_articles:12345")), article_ids)
        self.updates = [{"update_id": 101, "message": {"text": "ссылки 1 3", "chat": {"id": 12345, "type": "private"}}}]
        await self.sender.poll_once(timeout=0)
        sent = [kwargs["json"]["text"] for method, kwargs in self.calls if method == "sendMessage"]
        self.assertTrue(any("<b>Материалы</b>" in text and "1. Материал" in text for text in sent))
        self.assertTrue(any('<a href="https://example.com/1">Читать</a>' in text for text in sent))
        html_calls = [kwargs for method, kwargs in self.calls if method == "sendMessage" and kwargs["json"].get("parse_mode") == "HTML"]
        self.assertTrue(html_calls)
        links = sent[-1]
        self.assertIn("https://example.com/1", links)
        self.assertIn("https://example.com/3", links)
        self.assertNotIn("https://example.com/2", links)

    async def test_automatic_delivery_uses_personal_filters_and_auto_setting(self):
        article_ids = self.save_articles()
        self.sender.register_chat("12345")
        self.sender.register_chat("67890")
        disabled = self.sender.preferences("67890")
        disabled["auto"] = False
        self.sender.save_preferences("67890", disabled)
        received = []

        async def digest_handler(**kwargs):
            received.append(kwargs["preferences"])
            return {"markdown": "Дайджест", "article_ids": article_ids[:1]}

        self.sender.digest_handler = digest_handler
        result = await self.sender.send_automatic_digests()
        self.assertEqual(result["chats"], 1)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["scope"], "all")
        repeat = await self.sender.send_automatic_digests()
        self.assertEqual(repeat["chats"], 0)


if __name__ == "__main__":
    unittest.main()
