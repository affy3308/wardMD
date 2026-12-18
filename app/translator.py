import asyncio
import logging
import re
import threading
from pathlib import Path

import httpx

from app import config
from app.db import Database

logger = logging.getLogger("wardmd.translator")

TECHNICAL_TERMS = (
    "ZX Evolution", "ZX Spectrum", "Raspberry Pi", "Home Assistant", "MajorDoMo",
    "Arduino", "ESP32", "ESP8266", "Rust", "MQTT", "Modbus", "KNX", "Zigbee",
    "Z-Wave", "LoRaWAN", "BACnet", "Linux", "Docker", "PropTech", "BMS", "SCADA",
    "IoT", "API", "SDK",
)


def protect_technical_terms(text: str) -> tuple[str, dict[str, str]]:
    protected = {}
    pattern = re.compile(
        r"(?<![0-9A-Za-z])(" + "|".join(re.escape(term) for term in TECHNICAL_TERMS) + r")(?![0-9A-Za-z])",
        flags=re.I,
    )

    def replace(match: re.Match) -> str:
        token = f"WARDMDTERM{len(protected)}XQ"
        protected[token] = match.group(1)
        return token

    return pattern.sub(replace, text or ""), protected


def restore_technical_terms(text: str, protected: dict[str, str]) -> str:
    restored = text or ""
    for token, original in protected.items():
        restored = re.sub(re.escape(token), lambda _: original, restored, flags=re.I)
    return restored


def naturalize_translated_title(original: str, translated: str) -> str:
    title = translated.strip()
    if re.search(r"\bported\s+to\b", original or "", flags=re.I):
        title = re.sub(r"\b(?:войд[её]т|выйдет)\s+(?:на|во?|в)\b", "портировано на", title, flags=re.I)
        title = re.sub(r"\bбудет\s+(?:портирован[оа]?|перенесен[оа]?)\b", "портировано", title, flags=re.I)
    return title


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


def local_translation_segments(text: str, limit: int = 700) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    segments = []
    current = ""
    for sentence in sentences:
        if not sentence:
            continue
        if len(sentence) > limit:
            if current:
                segments.append(current)
                current = ""
            segments.extend(translation_chunks(sentence, limit))
        elif len(current) + len(sentence) + 1 > limit:
            if current:
                segments.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        segments.append(current)
    return segments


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


class LocalEnglishRussianTranslator:
    def __init__(self, model_dir: Path):
        self.model_dir = Path(model_dir)
        self._model = None
        self._sentencepiece = None
        self._lock = threading.Lock()

    @property
    def ready(self) -> bool:
        required = (
            "sentencepiece.model",
            "model/model.bin",
            "model/config.json",
            "model/shared_vocabulary.json",
        )
        return all((self.model_dir / name).is_file() and (self.model_dir / name).stat().st_size > 0 for name in required)

    def _load(self) -> None:
        if self._model is not None:
            return
        if not self.ready:
            raise TranslationError("Локальная модель перевода не установлена")
        try:
            import ctranslate2
            import sentencepiece

            self._sentencepiece = sentencepiece.SentencePieceProcessor(model_file=str(self.model_dir / "sentencepiece.model"))
            self._model = ctranslate2.Translator(
                str(self.model_dir / "model"),
                device="cpu",
                compute_type="int8",
                inter_threads=1,
                intra_threads=1,
            )
        except Exception as exc:
            raise TranslationError(f"Локальная модель перевода не загрузилась: {exc}") from exc

    def translate(self, text: str) -> str:
        segments = local_translation_segments(text)
        if not segments:
            return ""
        with self._lock:
            self._load()
            try:
                tokenized = [self._sentencepiece.encode(segment, out_type=str) for segment in segments]
                results = self._model.translate_batch(
                    tokenized,
                    beam_size=1,
                    max_batch_size=1,
                    max_decoding_length=512,
                )
                translated = [self._sentencepiece.decode(result.hypotheses[0]) for result in results]
            except Exception as exc:
                raise TranslationError(f"Локальный перевод не выполнен: {exc}") from exc
        if len(translated) != len(segments) or not all(item.strip() for item in translated):
            raise TranslationError("Локальный переводчик вернул неполный перевод")
        return " ".join(item.strip() for item in translated)


class ArticleTranslator:
    def __init__(self, db: Database, local_translator=None):
        self.db = db
        self.local = local_translator or LocalEnglishRussianTranslator(config.LOCAL_TRANSLATION_MODEL_DIR)
        self._web_available = True
        self._web_error = ""
        self._run_lock = asyncio.Lock()
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(45.0, connect=15.0),
            follow_redirects=True,
            trust_env=False,
            headers={"User-Agent": "Mozilla/5.0 WardMD/1.0"},
        )

    @property
    def local_ready(self) -> bool:
        return bool(self.local and self.local.ready)

    async def close(self) -> None:
        await self.client.aclose()

    async def _translate_web(self, chunk: str) -> str:
        response = await self.client.get(
            config.FREE_TRANSLATION_URL,
            params={"client": "gtx", "sl": "auto", "tl": "ru", "dt": "t", "q": chunk},
        )
        response.raise_for_status()
        return parse_google_translation(response.json())

    async def _translate_local(self, chunk: str) -> str:
        try:
            return await asyncio.to_thread(self.local.translate, chunk)
        except Exception as exc:
            detail = f"; веб-перевод недоступен: {self._web_error}" if self._web_error else ""
            raise TranslationError(f"Локальный бесплатный перевод не выполнен: {exc}{detail}") from exc

    async def translate_text(self, text: str, language: str = "en") -> str:
        protected_text, protected = protect_technical_terms(text)
        chunks = translation_chunks(protected_text, config.FREE_TRANSLATION_CHUNK_CHARS)
        translated_chunks = []
        english = (language or "en").lower().split("-")[0] == "en"
        for index, chunk in enumerate(chunks):
            if self._web_available:
                try:
                    translated_chunks.append(await self._translate_web(chunk))
                except Exception as exc:
                    self._web_available = False
                    self._web_error = str(exc)
                    logger.warning("Free web translation unavailable; using the local English-Russian model: %s", exc)
                    if not english:
                        raise TranslationError(f"Бесплатный веб-перевод недоступен: {exc}; локальная модель поддерживает только английский") from exc
                    translated_chunks.append(await self._translate_local(chunk))
            else:
                if not english:
                    raise TranslationError(f"Бесплатный веб-перевод недоступен: {self._web_error}; локальная модель поддерживает только английский")
                translated_chunks.append(await self._translate_local(chunk))
            if index + 1 < len(chunks) and self._web_available and config.FREE_TRANSLATION_DELAY_SECONDS:
                await asyncio.sleep(config.FREE_TRANSLATION_DELAY_SECONDS)
        return restore_technical_terms("\n".join(translated_chunks), protected)

    async def translate_article(self, article: dict) -> dict[str, str]:
        content = (article.get("content_text") or article.get("summary") or "")[:config.TRANSLATION_CONTENT_CHARS]
        language = article.get("language", "en")
        title = article.get("title", "")
        title_context = (article.get("summary") or content)[:900]
        title_payload = f"{title}\n{title_context}" if title_context else title
        translated_title_payload = await self.translate_text(title_payload, language)
        title_ru = naturalize_translated_title(title, translated_title_payload.split("\n", 1)[0])
        summary_ru = await self.translate_text(article.get("summary", ""), language)
        content_text_ru = await self.translate_text(content, language)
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
        async with self._run_lock:
            self._web_available = True
            self._web_error = ""
            articles = await asyncio.to_thread(self.db.pending_translations, config.TRANSLATION_BATCH_SIZE)
            semaphore = asyncio.Semaphore(config.TRANSLATION_CONCURRENCY)
            results = await asyncio.gather(*(self._translate_and_save(article, semaphore) for article in articles))
            return sum(results)
