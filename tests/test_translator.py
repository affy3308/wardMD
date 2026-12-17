import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import config
from app.db import Database
from app.translator import ArticleTranslator, TranslationError, parse_google_translation, translation_chunks


def foreign_article():
    return {
        "url": "https://example.com/matter", "title": "A Matter sensor for smart homes", "source": "International",
        "published_at": "2026-05-11T12:00:00+00:00", "summary": "A Thread sensor", "content_text": "Full text",
        "content_type": "industry", "tags": ["железо_и_датчики"], "country": "US", "language": "en",
        "scope": "international", "translation_status": "pending",
    }


class FakeResponse:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        return None

    def json(self):
        return [[[f"Перевод: {self.text}", self.text]]]


class FakeGoogleClient:
    def __init__(self, error=False):
        self.error = error
        self.calls = []

    async def get(self, url, **kwargs):
        text = kwargs["params"]["q"]
        self.calls.append(text)
        if self.error:
            raise RuntimeError("temporary API failure")
        return FakeResponse(text)

    async def aclose(self):
        return None


class ConcurrentGoogleClient:
    def __init__(self):
        self.active = 0
        self.max_active = 0
        self.requests = []

    async def get(self, url, **kwargs):
        self.requests.append(kwargs)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        await asyncio.sleep(0.02)
        self.active -= 1
        return FakeResponse(kwargs["params"]["q"])

    async def aclose(self):
        return None


class TranslatorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "translation.db")
        self.db.save_articles([foreign_article()])
        with patch("app.config.MOONSHOT_API_KEY", ""):
            self.translator = ArticleTranslator(self.db)

    async def asyncTearDown(self):
        await self.translator.close()
        self.temp.cleanup()

    async def test_google_payload_is_parsed(self):
        self.assertEqual(parse_google_translation([[["Датчик", "Sensor"]]]), "Датчик")
        with self.assertRaises(TranslationError):
            parse_google_translation("not json")

    async def test_free_translation_is_saved_without_kimi_key(self):
        self.translator.client = FakeGoogleClient()
        self.assertEqual(await self.translator.translate_pending(), 1)
        article = self.db.get_articles([1])[0]
        self.assertEqual(article["translation_status"], "translated")
        self.assertEqual(article["title_ru"], "Перевод: A Matter sensor for smart homes")

    async def test_failure_is_recorded_and_original_is_preserved(self):
        self.translator.client = FakeGoogleClient(error=True)
        self.assertEqual(await self.translator.translate_pending(), 0)
        article = self.db.get_articles([1])[0]
        self.assertEqual(article["translation_status"], "failed")
        self.assertEqual(article["title"], "A Matter sensor for smart homes")
        self.assertIn("temporary API failure", article["translation_error"])

    async def test_long_text_is_chunked_without_loss(self):
        text = "alpha " * 500
        chunks = translation_chunks(text, 500)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 500 for chunk in chunks))
        self.assertEqual(" ".join(chunks), text.strip())

    async def test_quota_error_is_public_safe(self):
        error = RuntimeError("org-example <ak-prefix> insufficient balance secret-full")
        with patch("app.config.MOONSHOT_API_KEY", "secret-full"):
            message = config.safe_ai_error(error)
        self.assertIn("недостатка средств", message)
        self.assertNotIn("org-example", message)
        self.assertNotIn("ak-prefix", message)
        self.assertNotIn("secret-full", message)

    async def test_translation_is_parallel_but_bounded(self):
        articles = []
        for index in range(2, 6):
            item = foreign_article()
            item["url"] = f"https://example.com/matter-{index}"
            item["title"] = f"Matter sensor {index} for smart homes"
            articles.append(item)
        self.db.save_articles(articles)
        client = ConcurrentGoogleClient()
        self.translator.client = client
        with patch("app.translator.config.TRANSLATION_CONCURRENCY", 2):
            self.assertEqual(await self.translator.translate_pending(), 5)
        self.assertEqual(client.max_active, 2)
        self.assertTrue(all(request["params"]["tl"] == "ru" for request in client.requests))
        self.assertTrue(all("key" not in request["params"] for request in client.requests))


if __name__ == "__main__":
    unittest.main()
