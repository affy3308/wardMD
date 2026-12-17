import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import config
from app.db import Database
from app.translator import ArticleTranslator, TranslationError, parse_translation


def foreign_article():
    return {
        "url": "https://example.com/matter", "title": "A Matter sensor for smart homes", "source": "International",
        "published_at": "2026-05-11T12:00:00+00:00", "summary": "A Thread sensor", "content_text": "Full text",
        "content_type": "industry", "tags": ["железо_и_датчики"], "country": "US", "language": "en",
        "scope": "international", "translation_status": "pending",
    }


class FakeCompletions:
    def __init__(self, error=False):
        self.error = error

    async def create(self, **kwargs):
        if self.error:
            raise RuntimeError("temporary API failure")
        content = '```json\n{"title_ru":"Датчик Matter","summary_ru":"Датчик Thread","content_text_ru":"Полный русский текст"}\n```'
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


class ConcurrentCompletions:
    def __init__(self):
        self.active = 0
        self.max_active = 0
        self.requests = []

    async def create(self, **kwargs):
        self.requests.append(kwargs)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        await asyncio.sleep(0.02)
        self.active -= 1
        content = '{"title_ru":"Перевод","summary_ru":"Анонс","content_text_ru":"Текст"}'
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


class TranslatorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "translation.db")
        self.db.save_articles([foreign_article()])
        with patch("app.translator.config.MOONSHOT_API_KEY", ""):
            self.translator = ArticleTranslator(self.db)

    def tearDown(self):
        self.temp.cleanup()

    async def test_fenced_json_is_parsed(self):
        result = parse_translation('```json\n{"title_ru":"Заголовок","summary_ru":"","content_text_ru":"Текст"}\n```')
        self.assertEqual(result["title_ru"], "Заголовок")
        with self.assertRaises(TranslationError):
            parse_translation("not json")

    async def test_successful_translation_is_saved(self):
        self.translator.client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
        self.assertEqual(await self.translator.translate_pending(), 1)
        article = self.db.get_articles([1])[0]
        self.assertEqual(article["translation_status"], "translated")
        self.assertEqual(article["title_ru"], "Датчик Matter")

    async def test_failure_is_recorded_and_original_is_preserved(self):
        self.translator.client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions(error=True)))
        self.assertEqual(await self.translator.translate_pending(), 0)
        article = self.db.get_articles([1])[0]
        self.assertEqual(article["translation_status"], "failed")
        self.assertEqual(article["title"], "A Matter sensor for smart homes")
        self.assertIn("temporary API failure", article["translation_error"])

    async def test_missing_key_leaves_article_pending(self):
        self.assertEqual(await self.translator.translate_pending(), 0)
        self.assertEqual(self.db.get_articles([1])[0]["translation_status"], "pending")

    async def test_quota_error_is_public_safe(self):
        error = RuntimeError("org-example <ak-prefix> insufficient balance secret-full")
        with patch("app.config.MOONSHOT_API_KEY", "secret-full"):
            message = config.safe_ai_error(error)
        self.assertIn("недостатка средств", message)
        self.assertNotIn("org-example", message)
        self.assertNotIn("ak-prefix", message)
        self.assertNotIn("secret-full", message)

    async def test_translation_is_parallel_but_bounded_and_disables_thinking(self):
        articles = []
        for index in range(2, 6):
            item = foreign_article()
            item["url"] = f"https://example.com/matter-{index}"
            item["title"] = f"Matter sensor {index} for smart homes"
            articles.append(item)
        self.db.save_articles(articles)
        completions = ConcurrentCompletions()
        self.translator.client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        with patch("app.translator.config.TRANSLATION_CONCURRENCY", 2):
            self.assertEqual(await self.translator.translate_pending(), 5)
        self.assertEqual(completions.max_active, 2)
        self.assertTrue(all(request["extra_body"] == {"thinking": {"type": "disabled"}} for request in completions.requests))


if __name__ == "__main__":
    unittest.main()
