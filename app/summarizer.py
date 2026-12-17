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


async def summarize_articles(articles: list[dict]) -> str:
    if not config.MOONSHOT_API_KEY:
        raise SummaryUnavailable("Не задан MOONSHOT_API_KEY в серверном .env")
    if not articles:
        raise ValueError("Нет свежих материалов для дайджеста")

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
    except Exception as exc:
        raise SummaryUnavailable(f"Kimi API не ответил: {exc}") from exc
    finally:
        await client.close()
    content = response.choices[0].message.content if response.choices else ""
    if not content:
        raise SummaryUnavailable("Kimi API вернул пустой ответ")
    content = re.sub(r"^\s*[-*+]\s+\[[ xX]\]\s+", "- ", content, flags=re.M)
    return content.replace("✅", "").replace("✔", "").replace("☑", "").strip()
