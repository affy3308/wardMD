import asyncio
import html
import logging
import random
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlparse

import feedparser
import httpx
from bs4 import BeautifulSoup

from app import config
from app.classifier import classify
from app.db import Database
from app.keywords import RSS_FEEDS, SEARCH_QUERIES, VC_SECTIONS

logger = logging.getLogger("wardmd.parser")
USER_AGENTS = [
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36 WardMD/1.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36 WardMD/1.0",
]


def clean_html(value: str) -> str:
    if not value:
        return ""
    soup = BeautifulSoup(value, "html.parser")
    for element in soup(["script", "style", "noscript"]):
        element.decompose()
    return " ".join(soup.get_text(" ", strip=True).split())


def iso_date(value: datetime | date | None) -> str | None:
    if not value:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        value = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def entry_date(entry: dict) -> str | None:
    struct = entry.get("published_parsed") or entry.get("updated_parsed")
    if struct:
        return iso_date(datetime.fromtimestamp(datetime(*struct[:6], tzinfo=timezone.utc).timestamp(), timezone.utc))
    for key in ("published", "updated", "date"):
        if entry.get(key):
            try:
                return iso_date(parsedate_to_datetime(entry[key]))
            except (TypeError, ValueError):
                pass
    return None


def allowed_date(value: str | None) -> bool:
    if not value:
        return False
    return datetime.fromisoformat(value).date() >= config.ARCHIVE_START


def make_article(url: str, title: str, source: str, published_at: str | None, summary: str, content: str = "") -> dict | None:
    title = html.unescape(" ".join((title or "").split()))
    url = html.unescape((url or "").strip())
    summary = html.unescape(" ".join((summary or "").split()))[:4000]
    content = html.unescape(" ".join((content or "").split()))[:50000]
    if not title or not url or not allowed_date(published_at):
        return None
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    result = classify(title, summary, content)
    if not result["relevant"]:
        return None
    return {
        "url": url,
        "title": title,
        "source": source,
        "published_at": published_at,
        "summary": summary or content[:700],
        "content_text": content or summary,
        "content_type": result["content_type"],
        "tags": result["tags"],
    }


class NewsParser:
    def __init__(self, db: Database):
        self.db = db
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(25.0, connect=10.0),
            follow_redirects=True,
            limits=httpx.Limits(max_connections=6, max_keepalive_connections=3),
        )

    async def close(self) -> None:
        await self.client.aclose()

    async def get(self, url: str) -> httpx.Response:
        await asyncio.sleep(config.PARSER_DELAY_SECONDS + random.uniform(0.05, 0.35))
        response = await self.client.get(url, headers={"User-Agent": random.choice(USER_AGENTS)})
        response.raise_for_status()
        return response

    async def collect(self, backfill: bool = False) -> list[dict]:
        articles: dict[str, dict] = {}

        def add(items: list[dict | None]) -> None:
            for item in items:
                if item:
                    articles.setdefault(item["url"], item)

        for feed in RSS_FEEDS:
            try:
                response = await self.get(feed["url"])
                parsed = feedparser.parse(response.content)
                items = []
                for entry in parsed.entries:
                    published = entry_date(entry)
                    if published and not allowed_date(published):
                        continue
                    content_parts = entry.get("content", [])
                    raw_content = "\n".join(part.get("value", "") for part in content_parts)
                    summary = clean_html(entry.get("summary", ""))
                    content = clean_html(raw_content) or summary
                    items.append(make_article(entry.get("link", ""), entry.get("title", ""), feed["name"], published, summary, content))
                add(items)
            except Exception as exc:
                logger.warning("RSS source failed %s: %s", feed["name"], exc)

        if backfill:
            for query in SEARCH_QUERIES:
                await self._backfill_habr(query, articles)
            for section in VC_SECTIONS:
                await self._backfill_vc(section, articles)
        else:
            for query in SEARCH_QUERIES[:8]:
                try:
                    add(await self._habr_search(query, 1))
                except Exception as exc:
                    logger.warning("Habr update failed for %s: %s", query, exc)

        unique_titles: dict[str, dict] = {}
        for article in articles.values():
            from app.classifier import title_key
            unique_titles.setdefault(title_key(article["title"]), article)
        return sorted(unique_titles.values(), key=lambda item: item["published_at"], reverse=True)

    async def _backfill_habr(self, query: str, articles: dict[str, dict]) -> None:
        for page in range(1, config.BACKFILL_MAX_PAGES + 1):
            try:
                batch = await self._habr_search(query, page)
            except Exception as exc:
                logger.warning("Habr backfill failed for %s page %s: %s", query, page, exc)
                break
            fresh = [item for item in batch if item]
            for item in fresh:
                articles.setdefault(item["url"], item)
            if not batch or len(batch) < 5:
                break

    async def _habr_search(self, query: str, page: int) -> list[dict | None]:
        await asyncio.sleep(config.PARSER_DELAY_SECONDS + random.uniform(0.05, 0.35))
        response = await self.client.get(
            "https://habr.com/ru/search/",
            params={"q": query, "target_type": "posts", "order": "date", "page": page},
            headers={"User-Agent": random.choice(USER_AGENTS)},
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        result = []
        for node in soup.select("article, .tm-articles-list__item"):
            link = node.select_one("a.tm-title__link, h2 a[href*='/post/'], h3 a[href*='/post/']")
            time_node = node.select_one("time")
            if not link or not time_node:
                continue
            published = time_node.get("datetime")
            if published:
                try:
                    published = iso_date(datetime.fromisoformat(published.replace("Z", "+00:00")))
                except ValueError:
                    published = None
            if published and not allowed_date(published):
                return result
            summary_node = node.select_one(".article-formatted-body, .tm-article-snippet__lead, .tm-article-body")
            result.append(make_article(urljoin("https://habr.com", link.get("href", "")), link.get_text(" ", strip=True), "Хабр — поиск", published, clean_html(str(summary_node)) if summary_node else ""))
        return result

    async def _backfill_vc(self, section: str, articles: dict[str, dict]) -> None:
        import re

        for page in range(1, min(config.BACKFILL_MAX_PAGES, 8) + 1):
            url = f"https://vc.ru/{section}" + (f"?page={page}" if page > 1 else "")
            try:
                response = await self.get(url)
            except Exception as exc:
                logger.warning("VC backfill failed for %s page %s: %s", section, page, exc)
                break
            soup = BeautifulSoup(response.text, "html.parser")
            found = 0
            for time_node in soup.select("time[datetime]"):
                raw_date = time_node.get("datetime", "")
                try:
                    published = iso_date(datetime.fromisoformat(raw_date.replace("Z", "+00:00")))
                except ValueError:
                    continue
                if published and not allowed_date(published):
                    return
                container = time_node
                selected_link = None
                for _ in range(6):
                    if not container.parent:
                        break
                    container = container.parent
                    for link in container.select("a[href]"):
                        href = link.get("href", "")
                        text = link.get_text(" ", strip=True)
                        if len(text) >= 18 and re.search(r"/\d+(?:[-/]|$)", href):
                            selected_link = link
                            break
                    if selected_link:
                        break
                if not selected_link:
                    continue
                item = make_article(
                    urljoin("https://vc.ru", selected_link.get("href", "")),
                    selected_link.get_text(" ", strip=True),
                    f"VC.ru — {section}",
                    published,
                    container.get_text(" ", strip=True)[:1200],
                )
                if item:
                    articles.setdefault(item["url"], item)
                    found += 1
            if found == 0:
                break
