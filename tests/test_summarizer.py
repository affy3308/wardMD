import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.summarizer import summarize_articles


class FakeOpenAI:
    prompt = ""

    def __init__(self, **kwargs):
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    async def create(self, **kwargs):
        FakeOpenAI.prompt = kwargs["messages"][1]["content"]
        content = "## Россия\n- [ ] Тест\n## Другие страны\n- Matter\n## Главный вывод\nКоротко."
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    async def close(self):
        return None


class SummarizerTests(unittest.IsolatedAsyncioTestCase):
    async def test_international_block_and_translation_are_used(self):
        articles = [
            {
                "id": 1, "scope": "russia", "country": "RU", "title": "Домофон", "summary": "СКУД",
                "content_text": "Текст", "source": "Хабр", "published_at": "2026-01-01T00:00:00+00:00",
                "url": "https://habr.com/1", "tags": [], "translation_status": "not_required",
            },
            {
                "id": 2, "scope": "international", "country": "US", "title": "Matter update", "title_ru": "Обновление Matter",
                "summary": "English", "summary_ru": "Русский анонс", "content_text": "English text",
                "content_text_ru": "Переведённый текст", "source": "CSA", "published_at": "2026-01-02T00:00:00+00:00",
                "url": "https://example.com/2", "tags": [], "translation_status": "translated",
            },
        ]
        with patch("app.summarizer.config.MOONSHOT_API_KEY", "test"), patch("app.summarizer.AsyncOpenAI", FakeOpenAI):
            result = await summarize_articles(articles)
        self.assertIn("## Другие страны", FakeOpenAI.prompt)
        self.assertIn("220–320 слов", FakeOpenAI.prompt)
        self.assertIn("Заголовок: Обновление Matter", FakeOpenAI.prompt)
        self.assertIn("Текст: Переведённый текст", FakeOpenAI.prompt)
        self.assertIn("# МЕЖДУНАРОДНЫЕ МАТЕРИАЛЫ", FakeOpenAI.prompt)
        self.assertIn("## Другие страны", result)
        self.assertNotIn("[ ]", result)

    async def test_free_fallback_works_without_api_key(self):
        articles = [{
            "id": 1, "scope": "russia", "country": "RU", "title": "Новый стандарт", "summary": "Требования для цифровых моделей",
            "content_text": "Текст", "source": "ДОМ.РФ", "published_at": "2026-01-01T00:00:00+00:00",
            "url": "https://example.com/standard", "tags": [],
        }]
        with patch("app.summarizer.config.MOONSHOT_API_KEY", ""):
            result = await summarize_articles(articles)
        self.assertIn("Новый стандарт", result)
        self.assertIn("https://example.com/standard", result)
        self.assertIn("## Другие страны", result)


if __name__ == "__main__":
    unittest.main()
