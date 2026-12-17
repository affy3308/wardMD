import tempfile
import unittest
from pathlib import Path

from app import config
from app.db import Database
from app.telegram import TelegramSender, split_message


class TelegramTests(unittest.TestCase):
    def test_long_digest_is_split_without_loss(self):
        text = "\n\n".join(f"Абзац {index} " + "текст " * 200 for index in range(12))
        chunks = split_message(text, 1000)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 1000 for chunk in chunks))
        for index in range(12):
            self.assertIn(f"Абзац {index}", "\n".join(chunks))


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


class TelegramPollingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.previous_token = config.TELEGRAM_BOT_TOKEN
        config.TELEGRAM_BOT_TOKEN = "test-token"
        self.db = Database(Path(self.temp.name) / "telegram.db")
        self.sender = TelegramSender(self.db)
        self.calls = []

        async def fake_api(client, method, **kwargs):
            self.calls.append((method, kwargs))
            if method == "getUpdates":
                return FakeResponse({"ok": True, "result": [{"update_id": 100, "message": {"text": "/start", "chat": {"id": 12345, "type": "private"}}}]})
            return FakeResponse({"ok": True, "result": {"message_id": 1}})

        self.sender._api = fake_api

    async def asyncTearDown(self):
        config.TELEGRAM_BOT_TOKEN = self.previous_token
        self.temp.cleanup()

    async def test_start_saves_chat_and_sends_confirmation(self):
        await self.sender.poll_once(timeout=0)
        self.assertEqual(self.db.get_setting("telegram_chat_id"), "12345")
        self.assertEqual(self.db.get_setting("telegram_update_offset"), "101")
        self.assertTrue((await self.sender.status())["chat_ready"])
        sent = [kwargs for method, kwargs in self.calls if method == "sendMessage"]
        self.assertEqual(len(sent), 1)
        self.assertIn("WardMD подключён", sent[0]["json"]["text"])
        self.assertEqual(await self.sender.discover_chat(), "12345")


if __name__ == "__main__":
    unittest.main()
