import asyncio
import json
import logging
import re

from openai import AsyncOpenAI

from app import config
from app.db import Database

logger = logging.getLogger("wardmd.translator")


class TranslationError(RuntimeError):
    pass


def parse_translation(content: str) -> dict[str, str]:
    value = (content or "").strip()
    value = re.sub(r"^```(?:json)?\s*|\s*```$", "", value, flags=re.I | re.S).strip()
    start = value.find("{")
    end = value.rfind("}")
    if start < 0 or end <= start:
        raise TranslationError("Kimi вернул перевод не в JSON")
    try:
        payload = json.loads(value[start:end + 1])
    except json.JSONDecodeError as exc:
        raise TranslationError("Не удалось разобрать JSON перевода") from exc
    if not isinstance(payload, dict):
        raise TranslationError("Kimi вернул неверную структуру перевода")
    result = {}
    for key in ("title_ru", "summary_ru", "content_text_ru"):
        field = payload.get(key, "")
        if not isinstance(field, str):
            raise TranslationError(f"Поле {key} должно быть строкой")
        result[key] = field.strip()
    if not result["title_ru"] or not result["content_text_ru"]:
        raise TranslationError("Kimi вернул неполный перевод")
    return result


class ArticleTranslator:
    def __init__(self, db: Database):
        self.db = db
        self.client = AsyncOpenAI(
            api_key=config.MOONSHOT_API_KEY,
            base_url=config.MOONSHOT_BASE_URL,
            timeout=120.0,
        ) if config.MOONSHOT_API_KEY else None

    async def close(self) -> None:
        if self.client:
            await self.client.close()

    async def translate_article(self, article: dict) -> dict[str, str]:
        if not self.client:
            raise TranslationError("Не задан MOONSHOT_API_KEY")
        original = {
            "title": article.get("title", ""),
            "summary": article.get("summary", ""),
            "content": (article.get("content_text") or article.get("summary") or "")[:config.TRANSLATION_CONTENT_CHARS],
            "language": article.get("language", "en"),
        }
        prompt = (
            "Переведи материал на русский язык. Сохрани технический смысл, названия компаний, продуктов, "
            "протоколов и единицы измерения. Ничего не добавляй, не сокращай текст и не делай выводов. "
            "Если краткого описания нет, оставь summary_ru пустой строкой. Верни только JSON без Markdown "
            "с тремя строковыми ключами: title_ru, summary_ru, content_text_ru.\n\n"
            + json.dumps(original, ensure_ascii=False)
        )
        try:
            response = await self.client.chat.completions.create(
                model=config.MOONSHOT_MODEL,
                messages=[
                    {"role": "system", "content": "Ты профессиональный технический переводчик IoT, PropTech и систем безопасности."},
                    {"role": "user", "content": prompt},
                ],
                extra_body={"thinking": {"type": "disabled"}},
            )
        except Exception as exc:
            raise TranslationError(f"Kimi API не ответил: {exc}") from exc
        content = response.choices[0].message.content if response.choices else ""
        if not content:
            raise TranslationError("Kimi API вернул пустой перевод")
        result = parse_translation(content)
        result["title_ru"] = result["title_ru"][:1000]
        result["summary_ru"] = result["summary_ru"][:4000]
        result["content_text_ru"] = result["content_text_ru"][:50000]
        return result

    async def _translate_and_save(self, article: dict, semaphore: asyncio.Semaphore) -> bool:
        try:
            async with semaphore:
                result = await self.translate_article(article)
            await asyncio.to_thread(
                self.db.save_translation,
                article["id"], result["title_ru"], result["summary_ru"], result["content_text_ru"],
            )
            return True
        except Exception as exc:
            safe_error = str(exc)
            if config.MOONSHOT_API_KEY:
                safe_error = safe_error.replace(config.MOONSHOT_API_KEY, "[redacted]")
            await asyncio.to_thread(self.db.fail_translation, article["id"], safe_error)
            logger.warning("Translation failed for article %s: %s", article["id"], safe_error)
            return False

    async def translate_pending(self) -> int:
        if not self.client:
            return 0
        articles = await asyncio.to_thread(self.db.pending_translations, config.TRANSLATION_BATCH_SIZE)
        semaphore = asyncio.Semaphore(config.TRANSLATION_CONCURRENCY)
        results = await asyncio.gather(*(self._translate_and_save(article, semaphore) for article in articles))
        return sum(results)
