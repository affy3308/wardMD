import asyncio
import logging

import httpx

from app import config
from app.db import Database

logger = logging.getLogger("wardmd.translator")


class TranslationError(RuntimeError):
    pass


def translation_chunks(text: str, limit: int = 1800) -> list[str]:
    remaining = (text or "").strip()
    if not remaining:
        return []
    chunks = []
    while len(remaining) > limit:
        cut = remaining.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = remaining.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


def parse_google_translation(payload) -> str:
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], list):
        raise TranslationError("Бесплатный переводчик вернул неверную структуру ответа")
    try:
        parts = payload[0]
        translated = "".join(part[0] for part in parts if isinstance(part, list) and part and part[0])
    except (IndexError, TypeError) as exc:
        raise TranslationError("Бесплатный переводчик вернул неверную структуру ответа") from exc
    if not translated.strip():
        raise TranslationError("Бесплатный переводчик вернул пустой перевод")
    return translated.strip()


class ArticleTranslator:
    def __init__(self, db: Database):
        self.db = db
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(45.0, connect=15.0),
            follow_redirects=True,
            trust_env=False,
            headers={"User-Agent": "Mozilla/5.0 WardMD/1.0"},
        )

    async def close(self) -> None:
        await self.client.aclose()

    async def translate_text(self, text: str) -> str:
        chunks = translation_chunks(text, config.FREE_TRANSLATION_CHUNK_CHARS)
        translated_chunks = []
        for index, chunk in enumerate(chunks):
            try:
                response = await self.client.get(
                    config.FREE_TRANSLATION_URL,
                    params={"client": "gtx", "sl": "auto", "tl": "ru", "dt": "t", "q": chunk},
                )
                response.raise_for_status()
                translated_chunks.append(parse_google_translation(response.json()))
            except Exception as exc:
                raise TranslationError(f"Бесплатный переводчик не ответил: {exc}") from exc
            if index + 1 < len(chunks) and config.FREE_TRANSLATION_DELAY_SECONDS:
                await asyncio.sleep(config.FREE_TRANSLATION_DELAY_SECONDS)
        return "\n".join(translated_chunks)

    async def translate_article(self, article: dict) -> dict[str, str]:
        content = (article.get("content_text") or article.get("summary") or "")[:config.TRANSLATION_CONTENT_CHARS]
        title_ru = await self.translate_text(article.get("title", ""))
        summary_ru = await self.translate_text(article.get("summary", ""))
        content_text_ru = await self.translate_text(content)
        if not title_ru or not content_text_ru:
            raise TranslationError("Бесплатный переводчик вернул неполный перевод")
        return {
            "title_ru": title_ru[:1000],
            "summary_ru": summary_ru[:4000],
            "content_text_ru": content_text_ru[:50000],
        }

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
            safe_error = config.safe_ai_error(exc)
            await asyncio.to_thread(self.db.fail_translation, article["id"], safe_error)
            logger.warning("Translation failed for article %s: %s", article["id"], safe_error)
            return False

    async def translate_pending(self) -> int:
        articles = await asyncio.to_thread(self.db.pending_translations, config.TRANSLATION_BATCH_SIZE)
        semaphore = asyncio.Semaphore(config.TRANSLATION_CONCURRENCY)
        results = await asyncio.gather(*(self._translate_and_save(article, semaphore) for article in articles))
        return sum(results)
