import asyncio
import json
from datetime import datetime, timezone

from bs4 import BeautifulSoup

from app import config
from app.db import Database
from app.keywords import SOURCES
from app.parser import NewsParser


def inspect_response(parser: NewsParser, response, source_info: dict) -> dict:
    soup = BeautifulSoup(response.text, "html.parser")
    items, _ = parser._telegram_items(response.text, source_info)
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    return {
        "source": source_info["name"],
        "status": response.status_code,
        "url": str(response.url),
        "bytes": len(response.content),
        "title": title[:160],
        "post_nodes": len(soup.select(".tgme_widget_message[data-post]")),
        "text_nodes": len(soup.select(".tgme_widget_message_text")),
        "valid_posts": sum(item is not None for item in items),
    }


async def diagnose() -> list[dict]:
    parser = NewsParser.__new__(NewsParser)
    parser.clients = [("direct", NewsParser._new_client())]
    results = []
    try:
        for source_info in (item for item in SOURCES if item["kind"] == "telegram"):
            try:
                response = await parser.get(source_info["url"])
                results.append(inspect_response(parser, response, source_info))
            except Exception as exc:
                results.append({
                    "source": source_info["name"],
                    "url": source_info["url"],
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:500],
                })
    finally:
        for _, client in parser.clients:
            await client.aclose()
    return results


def main() -> None:
    db = Database(config.DATABASE_PATH)
    db.set_setting("telegram_source_diagnostics", json.dumps([{"status": "started"}]))
    try:
        results = asyncio.run(diagnose())
    except Exception as exc:
        db.set_setting("telegram_source_diagnostics", json.dumps([{
            "status": "fatal",
            "error_type": type(exc).__name__,
            "error": str(exc)[:500],
        }], ensure_ascii=False))
        raise
    db.set_setting("telegram_source_diagnostics", json.dumps(results, ensure_ascii=False))
    db.set_setting("telegram_source_diagnostics_at", datetime.now(timezone.utc).isoformat())
    print(f"WARDMD_TELEGRAM_DIAGNOSTICS_OK sources={len(results)}")


if __name__ == "__main__":
    main()
