import re

from openai import AsyncOpenAI

from app import config


class SummaryUnavailable(RuntimeError):
    pass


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
            summary = article.get("summary_ru") or article.get("summary") or "Открыть оригинал материала."
            summary = re.sub(r"\s+", " ", summary).strip()
            if len(summary) > 220:
                summary = summary[:217].rsplit(" ", 1)[0] + "…"
            lines.append(f"- **{title}.** {summary} [Источник: {article['source']}]({article['url']})")
        return lines or ["- Свежих материалов в этом разделе нет."]

    russian_count = sum(article.get("scope", "russia") == "russia" for article in articles)
    international_count = len(articles) - russian_count
    return "\n".join([
        "## Россия", *block("russia", 5),
        "## Другие страны", *block("international", 4),
        "## Главный вывод",
        f"В подборке {len(articles)} материалов: Россия — {russian_count}, другие страны — {international_count}. Подробности доступны по ссылкам на первоисточники.",
    ])


async def summarize_articles(articles: list[dict]) -> str:
    if not articles:
        raise ValueError("Нет свежих материалов для дайджеста")
    if not config.MOONSHOT_API_KEY:
        return fallback_summary(articles)

    russian = _materials(articles, "russia")
    international = _materials(articles, "international")
    prompt = (
        "Подготовь короткий деловой дайджест на русском языке только по материалам ниже. "
        "Не выдумывай факты, не добавляй внешние сведения и не смешивай российский и международный опыт. "
        "Общий объём — 220–320 слов. Используй обычные маркированные пункты, без чекбоксов, галочек, эмодзи, "
        "таблиц, вступлений и длинных описаний. В каждом пункте кратко назови событие и его практический смысл; "
        "добавь ссылку на источник в Markdown. Верни строго три раздела:\n"
        "## Россия\n3–5 пунктов о PropTech, девелопменте, умных зданиях, эксплуатации, СКУД, домофонии и ЖКХ.\n"
        "## Другие страны\n2–4 пункта отдельно о международных материалах. Если их нет, напиши одно короткое предложение об этом.\n"
        "## Главный вывод\nОдин абзац из 1–2 предложений для специалиста по внедрению и эксплуатации.\n\n"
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
    return content.replace("✅", "").replace("✔", "").replace("☑", "").strip()
