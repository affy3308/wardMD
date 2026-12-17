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
        text = (article.get("content_text_ru") or article.get("content_text") or summary)[:14000]
        materials.append(
            f"### Материал {index}\nЗаголовок: {title}\nОригинальный заголовок: {article['title']}\n"
            f"Источник: {article['source']}\nСтрана: {article.get('country', 'RU')}\n"
            f"Дата: {article['published_at']}\nСсылка: {article['url']}\nТеги: {', '.join(article.get('tags', []))}\n"
            f"Статус перевода: {article.get('translation_status', 'not_required')}\nТекст: {text}"
        )
    return materials


async def summarize_articles(articles: list[dict]) -> str:
    if not config.MOONSHOT_API_KEY:
        raise SummaryUnavailable("Не задан MOONSHOT_API_KEY в серверном .env")
    if not articles:
        raise ValueError("Не выбраны прочитанные статьи")

    russian = _materials(articles, "russia")
    international = _materials(articles, "international")
    prompt = (
        "Ты аналитик PropTech, умных зданий, СКУД/домофонии и ЖКХ. Проанализируй только материалы ниже. "
        "Не выдумывай факты и не добавляй сведения, которых в материалах нет. Верни отчёт на русском языке "
        "в Markdown строго с пятью разделами:\n"
        "## 1. Упомянутые игроки, платформы и железки\nПеречисли компании, устройства и протоколы с коротким контекстом и указанием географии.\n"
        "## 2. Россия: технологические и рыночные тренды\nОтметь повторяющиеся и значимые темы российских материалов. Если их нет, прямо укажи это.\n"
        "## 3. Россия: боли пользователей, баги и UX-проблемы\nЕсли данных нет, прямо так и напиши.\n"
        "## 4. Другие страны: международный блок\nОтдельно опиши зарубежные релизы, стандарты, протоколы, DIY, уязвимости и пользовательский опыт. "
        "Выдели, что может быть полезно для российской практики, не смешивая это с фактами о РФ. Если международных материалов нет, прямо укажи это.\n"
        "## 5. Главный вывод\nДай 3–5 ёмких тезисов для специалиста по эксплуатации и внедрению.\n\n"
        "# РОССИЙСКИЕ МАТЕРИАЛЫ\n" + ("\n\n".join(russian) if russian else "Нет выбранных материалов.")
        + "\n\n# МЕЖДУНАРОДНЫЕ МАТЕРИАЛЫ\n" + ("\n\n".join(international) if international else "Нет выбранных материалов.")
    )
    client = AsyncOpenAI(api_key=config.MOONSHOT_API_KEY, base_url=config.MOONSHOT_BASE_URL, timeout=180.0)
    try:
        response = await client.chat.completions.create(
            model=config.MOONSHOT_MODEL,
            messages=[
                {"role": "system", "content": "Ты готовишь точные деловые дайджесты на русском языке и не выдумываешь факты."},
                {"role": "user", "content": prompt},
            ],
        )
    except Exception as exc:
        raise SummaryUnavailable(f"Kimi API не ответил: {exc}") from exc
    finally:
        await client.close()
    content = response.choices[0].message.content if response.choices else ""
    if not content:
        raise SummaryUnavailable("Kimi API вернул пустой ответ")
    return content.strip()
