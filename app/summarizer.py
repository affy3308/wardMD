import re

from openai import AsyncOpenAI

from app import config


class SummaryUnavailable(RuntimeError):
    pass


DIGEST_TOPIC_LABELS = {
    "proptech_и_девелопмент": "PropTech и девелопмент",
    "умные_здания_и_BMS": "умные здания и BMS",
    "эксплуатация_и_УК": "эксплуатация и управляющие компании",
    "железо_и_датчики": "оборудование и датчики",
    "протоколы_и_DIY": "протоколы и DIY",
    "домофония_и_СКУД": "домофония и СКУД",
    "приложения_ЖКХ": "приложения ЖКХ",
    "бизнес_и_рынок": "бизнес и рынок",
    "ретро_и_хобби": "ретро и хобби",
    "разное": "смежные темы",
}


def select_digest_articles(articles: list[dict]) -> list[dict]:
    russian = [article for article in articles if article.get("scope", "russia") == "russia"][:3]
    international = [article for article in articles if article.get("scope", "russia") == "international"][:2]
    return russian + international


def _clean_title(value: str) -> str:
    title = re.sub(r"\s+", " ", value or "").strip()
    title = re.sub(r"\s+\d{1,2}[.]\d{1,2}[.]\d{4}(?:г[.]?)?\s*[.!?]*\s*$", "", title)
    title = re.sub(r"\s+\d{1,2}\s+[а-яё.]+\s+\d{4}\s*[.!?]*\s*$", "", title, flags=re.I)
    title = re.sub(r"([!?])[.]+$", r"\1", title.strip(" —–-"))
    return re.sub(r"[.]{2,}$", ".", title).strip()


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
        return ""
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
    articles = select_digest_articles(articles)

    def block(scope: str) -> list[str]:
        selected = [article for article in articles if article.get("scope", "russia") == scope]
        lines = []
        for article in selected:
            title = _clean_title(article.get("title_ru") or article["title"])
            summary = _compact_article_text(article)
            description = f" {summary}" if summary else ""
            lines.append(f"- **{title}**{description} [Читать: {article['source']}]({article['url']})")
        return lines or ["- Свежих материалов в этом разделе нет."]

    russian_count = sum(article.get("scope", "russia") == "russia" for article in articles)
    international_count = len(articles) - russian_count
    topic_counts: dict[str, int] = {}
    for article in articles:
        for tag in article.get("tags", []):
            topic_counts[tag] = topic_counts.get(tag, 0) + 1
    topics = sorted(topic_counts, key=lambda tag: (-topic_counts[tag], tag))[:2]
    topic_text = " и ".join(DIGEST_TOPIC_LABELS.get(tag, tag.replace("_", " ")) for tag in topics)
    focus = f" Основные темы — {topic_text}: материалы помогают оценить решения с учётом совместимости, внедрения и повседневной эксплуатации." if topic_text else ""
    return "\n".join([
        "## Россия", *block("russia"),
        "## Другие страны", *block("international"),
        "## Главный вывод",
        f"В дайджест вошли {len(articles)} материалов: Россия — {russian_count}, другие страны — {international_count}.{focus}",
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
    content = content.replace("✅", "").replace("✔", "").replace("☑", "")
    content = content.replace("Подробности — в оригинале материала.", "")
    content = content.replace("!.**", "!**").replace("?.**", "?**").strip()
    required_sections = ("## Россия", "## Другие страны", "## Главный вывод")
    has_link = re.search(r"\[[^\]]+\]\(https?://[^)]+\)", content)
    if len(content) > 3500 or not has_link or any(section not in content for section in required_sections):
        return fallback_summary(articles)
    return content
