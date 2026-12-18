import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import config
from app.db import Database
from app.translator import (
    ArticleTranslator,
    LocalEnglishRussianTranslator,
    TranslationError,
    local_translation_segments,
    naturalize_translated_title,
    parse_google_translation,
    translation_chunks,
)
from deploy.install_translation_model import REQUIRED_FILES, model_ready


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


class FakeLocalTranslator:
    def __init__(self, error=False):
        self.error = error
        self.calls = []
        self.ready = True

    def translate(self, text):
        self.calls.append(text)
        if self.error:
            raise RuntimeError("local model failure")
        return f"Локально: {text}"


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
        self.local = FakeLocalTranslator()
        with patch("app.config.MOONSHOT_API_KEY", ""):
            self.translator = ArticleTranslator(self.db, local_translator=self.local)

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
        self.assertEqual(self.local.calls, [])

    async def test_failure_is_recorded_and_original_is_preserved(self):
        self.translator.client = FakeGoogleClient(error=True)
        self.local.error = True
        self.assertEqual(await self.translator.translate_pending(), 0)
        article = self.db.get_articles([1])[0]
        self.assertEqual(article["translation_status"], "failed")
        self.assertEqual(article["title"], "A Matter sensor for smart homes")
        self.assertIn("temporary API failure", article["translation_error"])
        self.assertIn("local model failure", article["translation_error"])

    async def test_local_fallback_is_saved_and_web_circuit_opens(self):
        second = foreign_article()
        second["url"] = "https://example.com/matter-second"
        second["title"] = "A second Matter sensor"
        self.db.save_articles([second])
        client = FakeGoogleClient(error=True)
        self.translator.client = client
        self.assertEqual(await self.translator.translate_pending(), 2)
        articles = self.db.get_articles([1, 2])
        self.assertTrue(all(article["translation_status"] == "translated" for article in articles))
        self.assertEqual(articles[0]["title_ru"], "Локально: A Matter sensor for smart homes")
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(len(self.local.calls), 6)

    async def test_long_text_is_chunked_without_loss(self):
        text = "alpha " * 500
        chunks = translation_chunks(text, 500)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 500 for chunk in chunks))
        self.assertEqual(" ".join(chunks), text.strip())

    async def test_local_segments_preserve_text(self):
        text = "First smart home sensor. Second Matter device! Third Thread router?"
        segments = local_translation_segments(text, 40)
        self.assertGreater(len(segments), 1)
        self.assertTrue(all(len(segment) <= 40 for segment in segments))
        self.assertEqual(" ".join(segments), text)

    async def test_missing_local_model_is_not_ready(self):
        local = LocalEnglishRussianTranslator(Path(self.temp.name) / "missing-model")
        self.assertFalse(local.ready)
        with self.assertRaises(TranslationError):
            local.translate("Smart home")

    async def test_local_model_processes_one_segment_at_a_time(self):
        class FakeSentencePiece:
            def encode(self, text, out_type=str):
                return [text]

            def decode(self, tokens):
                return "Перевод"

        class FakeResult:
            hypotheses = [["Перевод"]]

        class FakeModel:
            def __init__(self):
                self.kwargs = None

            def translate_batch(self, tokenized, **kwargs):
                self.kwargs = kwargs
                return [FakeResult() for _ in tokenized]

        local = LocalEnglishRussianTranslator(Path(self.temp.name) / "unused-model")
        local._sentencepiece = FakeSentencePiece()
        local._model = FakeModel()
        self.assertEqual(local.translate("Smart building"), "Перевод")
        self.assertEqual(local._model.kwargs["max_batch_size"], 1)
        self.assertEqual(local._model.kwargs["beam_size"], 1)

    async def test_model_installer_accepts_only_complete_files(self):
        directory = Path(self.temp.name) / "model"
        self.assertFalse(model_ready(directory))
        for relative in REQUIRED_FILES:
            path = directory / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"model")
        self.assertTrue(model_ready(directory))

    async def test_glossary_is_preserved_and_title_uses_article_context(self):
        client = FakeGoogleClient()
        self.translator.client = client
        translated = await self.translator.translate_text("Rust, Arduino, ESP32 and ZX Evolution")
        self.assertEqual(translated, "Перевод: Rust, Arduino, ESP32 and ZX Evolution")
        article = foreign_article()
        article["title"] = "Heroes of Might and Magic II: Ported to the ZX Evolution"
        article["summary"] = "The completed port is already available for Rust and Arduino developers using ESP32."
        result = await self.translator.translate_article(article)
        self.assertIn("Heroes of Might and Magic II: Ported to the", client.calls[1])
        self.assertIn("The completed port is already available for", client.calls[1])
        self.assertNotIn("ZX Evolution", client.calls[1])
        self.assertNotIn(article["summary"], result["title_ru"])
        self.assertIn("ZX Evolution", result["title_ru"])
        self.assertEqual(
            naturalize_translated_title("Ported to the ZX Evolution", "Войдёт в ZX Evolution"),
            "портировано на ZX Evolution",
        )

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
        with patch("app.translator.config.TRANSLATION_CONCURRENCY", 2), patch(
            "app.translator.config.TRANSLATION_BATCH_SIZE", 10
        ):
            self.assertEqual(await self.translator.translate_pending(), 5)
        self.assertEqual(client.max_active, 2)
        self.assertTrue(all(request["params"]["tl"] == "ru" for request in client.requests))
        self.assertTrue(all("key" not in request["params"] for request in client.requests))


if __name__ == "__main__":
    unittest.main()
