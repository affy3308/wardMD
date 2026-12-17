import re

from openai import AsyncOpenAI

from app import config


class SummaryUnavailable(RuntimeError):
    pass


def _compact_article_text(article: dict, limit: int = 180) -> str:
    title = article.get("title_ru") or article.get("title") or ""
    candidates = [
        article.get("summary_ru") or article.get("summary") or "",
        article.get("content_text_ru") or article.get("content_text") or "",
    ]
    text = ""
    for candidate in candidates:
        cleaned = re.sub(r"<[^>]+>", " ", candidate)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if title and cleaned.casefold().startswith(title.casefold()):
            cleaned = cleaned[len(title):].lstrip(" .:;—–-")
        if cleaned:
            text = cleaned
            break
    if not text:
        return "Подробности — в оригинале материала."
    sentences = re.findall(r"[^.!?…]+[.!?…]+|[^.!?…]+$", text)
    if len(sentences) > 2:
        text = " ".join(sentence.strip() for sentence in sentences[:2])
    if len(text) <= limit:
        return text
    excerpt = text[:limit + 1]
    sentence_end = max(excerpt.rfind(mark) for mark in ".!?…")
    if sentence_end >= 80:
        return excerpt[:sentence_end + 1]
    return text[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:—–-") + "…"


def _materials(articles: list[dict], scope: str) -> list[str]:
    materials = []
    selected = [article for article in articles if article.get("scope", "russia") == scope]
    for index, article in enumerate(selected, 1):
        title = article.get("title_ru") or article["title"]
        summary = article.get("summary_ru") or article.get("summary") or ""
        text = (article.get("content_text_ru") or article.get("content_text") or summary)[:5000]
        materials.append(
            f"### Материал {index}\nЗаголовок: {title}\nОригинальный заголовок: {article['title']}\n"
            f"Источник: {article['source']}\nСтрана: {article.get('country', 'RU')}\n"
            f"Дата: {article['published_at']}\nСсылка: {article['url']}\nТеги: {', '.join(article.get('tags', []))}\n"
            f"Текст: {text}"
        )
    return materials


def fallback_summary(articles: list[dict]) -> str:
    def block(scope: str, limit: int) -> list[str]:
        selected = [article for article in articles if article.get("scope", "russia") == scope][:limit]
        lines = []
        for article in selected:
            title = article.get("title_ru") or article["title"]
            summary = _compact_article_text(article)
            lines.append(
                f"- **{title}.** {summary} [Читать: {article['source']}]({article['url']})"
            )
        return lines or ["- Свежих материалов в этом разделе нет."]

    russian_count = sum(article.get("scope", "russia") == "russia" for article in articles)
    international_count = len(articles) - russian_count
    return "\n".join([
        "## Россия", *block("russia", 3),
        "## Другие страны", *block("international", 2),
        "## Главный вывод",
        f"В подборке {len(articles)} материалов: Россия — {russian_count}, другие страны — {international_count}.",
    ])


async def summarize_articles(articles: list[dict]) -> str:
    if not articles:
        raise ValueError("Нет свежих материалов для дайджеста")
    if not config.MOONSHOT_API_KEY:
        return fallback_summary(articles)

    russian = _materials(articles, "russia")
    international = _materials(articles, "international")
    prompt = (
        "Подготовь лаконичный деловой дайджест на русском языке только по материалам ниже. "
        "Не выдумывай факты, не добавляй внешние сведения и не смешивай российский и международный опыт. "
        "Общий объём — 140–200 слов. Без чекбоксов, галочек, эмодзи, таблиц и вступлений. "
        "Каждый пункт строго в формате: - **Короткое название события.** Одно предложение до 30 слов: "
        "что произошло и какой это имеет практический смысл. [Читать: название источника](URL). "
        "Не дублируй название в описании и обязательно используй URL соответствующего материала. Верни строго три раздела:\n"
        "## Россия\nРовно 3 пункта о самых важных материалах по PropTech, девелопменту, умным зданиям, эксплуатации, СКУД, домофонии и ЖКХ.\n"
        "## Другие страны\nДо 2 пунктов отдельно о международных материалах. Если их нет, напиши одно короткое предложение об этом.\n"
        "## Главный вывод\nОдно предложение для специалиста по внедрению и эксплуатации.\n\n"
        "# РОССИЙСКИЕ МАТЕРИАЛЫ\n" + ("\n\n".join(russian) if russian else "Нет свежих материалов.")
        + "\n\n# МЕЖДУНАРОДНЫЕ МАТЕРИАЛЫ\n" + ("\n\n".join(international) if international else "Нет свежих материалов.")
    )
    client = AsyncOpenAI(api_key=config.MOONSHOT_API_KEY, base_url=config.MOONSHOT_BASE_URL, timeout=120.0)
    try:
        response = await client.chat.completions.create(
            model=config.MOONSHOT_MODEL,
            messages=[
                {"role": "system", "content": "Ты готовишь краткие и точные деловые дайджесты на русском языке."},
                {"role": "user", "content": prompt},
            ],
            extra_body={"thinking": {"type": "disabled"}},
        )
    except Exception:
        return fallback_summary(articles)
    finally:
        await client.close()
    content = response.choices[0].message.content if response.choices else ""
    if not content:
        return fallback_summary(articles)
    content = re.sub(r"^\s*[-*+]\s+\[[ xX]\]\s+", "- ", content, flags=re.M)
    content = content.replace("✅", "").replace("✔", "").replace("☑", "").strip()
    required_sections = ("## Россия", "## Другие страны", "## Главный вывод")
    has_link = re.search(r"\[[^\]]+\]\(https?://[^)]+\)", content)
    if len(content) > 3500 or not has_link or any(section not in content for section in required_sections):
        return fallback_summary(articles)
    return content
