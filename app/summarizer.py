from openai import AsyncOpenAI

from app import config


class SummaryUnavailable(RuntimeError):
    pass


async def summarize_articles(articles: list[dict]) -> str:
    if not config.MOONSHOT_API_KEY:
        raise SummaryUnavailable("Не задан MOONSHOT_API_KEY в серверном .env")
    if not articles:
        raise ValueError("Не выбраны прочитанные статьи")

    materials = []
    for index, article in enumerate(articles, 1):
        text = (article.get("content_text") or article.get("summary") or "")[:14000]
        materials.append(
            f"### Материал {index}\nЗаголовок: {article['title']}\nИсточник: {article['source']}\n"
            f"Дата: {article['published_at']}\nСсылка: {article['url']}\nТеги: {', '.join(article.get('tags', []))}\n"
            f"Текст: {text}"
        )
    prompt = (
        "Ты аналитик PropTech, умных зданий, СКУД/домофонии и ЖКХ. Проанализируй только прочитанные материалы ниже. "
        "Не выдумывай факты и не добавляй сведения, которых в материалах нет. Верни структурированный отчёт на русском языке "
        "в Markdown строго с четырьмя разделами:\n"
        "## 1. Упомянутые игроки, платформы и железки\nПеречисли компании, устройства и протоколы с коротким контекстом.\n"
        "## 2. Главные технологические и рыночные тренды\nОтметь повторяющиеся и значимые темы.\n"
        "## 3. Ключевые боли пользователей, баги и UX-проблемы\nЕсли данных нет, прямо так и напиши.\n"
        "## 4. Главный вывод\nДай 3–5 ёмких тезисов для специалиста по эксплуатации и внедрению.\n\n"
        + "\n\n".join(materials)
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
    content = response.choices[0].message.content if response.choices else ""
    if not content:
        raise SummaryUnavailable("Kimi API вернул пустой ответ")
    return content.strip()
