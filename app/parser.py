import asyncio
import html
import logging
import random
import re
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, parse_qsl, urlencode, urljoin, urlparse, urlsplit, urlunsplit

import feedparser
import httpx
from bs4 import BeautifulSoup

from app import config
from app.article_text import compact_preview, display_preview, needs_article_enrichment
from app.classifier import classify, title_key
from app.db import Database
from app.keywords import SEARCH_QUERIES, SOURCES, VC_SECTIONS

logger = logging.getLogger("wardmd.parser")
USER_AGENTS = [
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36 WardMD/1.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36 WardMD/1.0",
]
MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
    "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
    "январь": 1, "февраль": 2, "март": 3, "апрель": 4, "май": 5, "июнь": 6, "июль": 7,
    "август": 8, "сентябрь": 9, "октябрь": 10, "ноябрь": 11, "декабрь": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}


def clean_html(value: str) -> str:
    if not value:
        return ""
    soup = BeautifulSoup(value, "html.parser")
    for element in soup(["script", "style", "noscript"]):
        element.decompose()
    return " ".join(soup.get_text(" ", strip=True).split())


def smart_truncate(value: str, limit: int) -> str:
    value = (value or "").strip()
    if len(value) <= limit:
        return value
    excerpt = value[:limit + 1]
    sentence_end = max(excerpt.rfind(mark) for mark in (".", "!", "?", "…", "\n"))
    if sentence_end >= limit // 2:
        return excerpt[:sentence_end + 1].strip()
    word_end = excerpt.rfind(" ", 0, limit)
    if word_end > 0:
        return excerpt[:word_end].rstrip(" ,;:—–-") + "…"
    return value


def normalize_article_text(value: str, limit: int) -> str:
    value = html.unescape(value or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [" ".join(line.split()) for line in value.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", text)
    return smart_truncate(text.strip(), limit)


def clean_article_title(value: str) -> str:
    title = html.unescape(" ".join((value or "").split()))
    title = re.sub(r"^(?:Copy of\s+)+", "", title, flags=re.I).strip()
    for pattern in (
        r"\s+\d{1,2}\s+[а-яё.]+\s+\d{4}\s*[.!?]*\s*$",
        r"\s+\d{1,2}[.]\d{1,2}[.]\d{4}(?:г[.]?)?\s*[.!?]*\s*$",
    ):
        match = re.search(pattern, title, flags=re.I)
        if match and not re.search(r"(?:^|\s)(?:с|по|до|от|за|на|в|во|к|о|об|при)$", title[:match.start()].rstrip(), re.I):
            title = title[:match.start()].rstrip()
    title = title.strip(" —–-")
    title = re.sub(r"([!?])[.]+$", r"\1", title)
    return re.sub(r"[.]{2,}$", ".", title).strip()


def date_only_text(value: str) -> bool:
    text = " ".join((value or "").split())
    return bool(re.fullmatch(
        r"(?:\d{4}-\d{2}-\d{2}(?:[T ][^ ]+)?|\d{1,2}[.]\d{1,2}[.]\d{4}(?:г[.]?)?|\d{1,2}\s+[а-яё.]+\s+\d{4})(?:\s*,?\s*\d{1,2}:\d{2})?",
        text,
        re.I,
    ))


def card_link_title(link) -> str:
    title_node = link.select_one(".news-title, .article-title, .card-title, .entry-title, [itemprop='headline']")
    if not title_node:
        title_node = link.find_parent(["h1", "h2", "h3", "h4"])
    return clean_article_title((title_node or link).get_text(" ", strip=True))


def structured_html_text(value: str) -> str:
    if not value:
        return ""
    soup = BeautifulSoup(value, "html.parser")
    for element in soup(["script", "style", "noscript", "svg", "form", "button", "table"]):
        element.decompose()
    for element in soup.find_all("li"):
        element.insert(0, "- ")
    for element in soup.find_all(["br", "p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"]):
        element.append("\n")
    return normalize_article_text(soup.get_text(" "), 50000)


def public_image_url(value: str, base_url: str = "") -> str:
    raw = html.unescape((value or "").strip())
    if not raw:
        return ""
    absolute = urljoin(base_url, raw)
    parsed = urlparse(absolute)
    return absolute if parsed.scheme == "https" and parsed.netloc else ""


def entry_image(entry: dict, raw_content: str, base_url: str) -> str:
    for key in ("media_content", "media_thumbnail"):
        for candidate in entry.get(key, []):
            image = public_image_url(candidate.get("url", ""), base_url)
            if image:
                return image
    for candidate in list(entry.get("enclosures", [])) + list(entry.get("links", [])):
        if "image" in str(candidate.get("type", "")).lower():
            image = public_image_url(candidate.get("href") or candidate.get("url") or "", base_url)
            if image:
                return image
    soup = BeautifulSoup(raw_content or entry.get("summary", ""), "html.parser")
    node = soup.select_one("img[src], img[data-src]")
    return public_image_url((node.get("src") or node.get("data-src")) if node else "", base_url)


def node_image(node, base_url: str) -> str:
    if not node:
        return ""
    image = node.select_one("img[src], img[data-src], source[srcset]")
    if image:
        value = image.get("src") or image.get("data-src") or image.get("srcset", "").split(" ")[0]
        result = public_image_url(value, base_url)
        if result:
            return result
    for candidate in node.select("[style]"):
        match = re.search(r"background(?:-image)?\s*:\s*url\(['\"]?([^)'\"]+)", candidate.get("style", ""), re.I)
        if match:
            result = public_image_url(match.group(1), base_url)
            if result:
                return result
    return ""


def iso_date(value: datetime | date | None) -> str | None:
    if not value:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        value = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def parse_date(value: str | None) -> str | None:
    value = " ".join((value or "").split()).strip()
    value = re.sub(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)(?!\w)", r"\1", value, flags=re.I)
    if not value:
        return None
    try:
        return iso_date(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        pass
    try:
        return iso_date(parsedate_to_datetime(value))
    except (TypeError, ValueError):
        pass
    numeric = re.search(r"(?<!\d)(\d{1,2})[.](\d{1,2})[.](\d{4})(?!\d)", value)
    if numeric:
        day, month, year = map(int, numeric.groups())
        try:
            return iso_date(datetime(year, month, day, tzinfo=timezone.utc))
        except ValueError:
            return None
    lowered = value.lower().replace("ё", "е")
    match = re.search(r"(?<!\d)(\d{1,2})\s+([a-zа-я.]+)(?:\s*,)?\s+(\d{4})(?!\d)", lowered)
    if not match:
        match = re.search(r"\b([a-z.]+)\s+(\d{1,2})(?:,|\s)\s*(\d{4})(?!\d)", lowered)
        if match:
            month_name, day, year = match.groups()
        else:
            return None
    else:
        day, month_name, year = match.groups()
    month = MONTHS.get(month_name.rstrip("."))
    if not month:
        return None
    try:
        return iso_date(datetime(int(year), month, int(day), tzinfo=timezone.utc))
    except ValueError:
        return None


def entry_date(entry: dict) -> str | None:
    struct = entry.get("published_parsed") or entry.get("updated_parsed")
    if struct:
        return iso_date(datetime(*struct[:6], tzinfo=timezone.utc))
    for key in ("published", "updated", "date"):
        if entry.get(key):
            parsed = parse_date(entry[key])
            if parsed:
                return parsed
    return None


def allowed_date(value: str | None) -> bool:
    if not value:
        return False
    try:
        return datetime.fromisoformat(value).date() >= config.ARCHIVE_START
    except ValueError:
        return False


def diagnostic_url(value) -> str:
    parsed = urlsplit(str(value))
    netloc = parsed.netloc.rsplit("@", 1)[-1]
    return urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))


def make_article(
    url: str,
    title: str,
    source: str,
    published_at: str | None,
    summary: str,
    content: str = "",
    *,
    source_info: dict | None = None,
    image_url: str = "",
) -> dict | None:
    title = clean_article_title(title)
    url = html.unescape((url or "").strip())
    summary = normalize_article_text(summary, 4000)
    content = normalize_article_text(content, 50000)
    if not title or not url or not allowed_date(published_at):
        return None
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    result = classify(title, summary, content)
    source_info = source_info or {}
    country = source_info.get("country", "RU")
    language = source_info.get("language", "ru")
    scope = source_info.get("scope") or ("russia" if country == "RU" else "international")
    return {
        "url": url,
        "title": title,
        "source": source,
        "published_at": published_at,
        "summary": display_preview(summary, content),
        "content_text": content or summary,
        "image_url": public_image_url(image_url, url),
        "content_type": result["content_type"],
        "tags": result["tags"],
        "country": country,
        "language": language,
        "scope": scope,
        "title_ru": "",
        "summary_ru": "",
        "content_text_ru": "",
        "translation_status": "not_required" if language == "ru" else "pending",
        "translation_error": "",
    }


class NewsParser:
    def __init__(self, db: Database):
        self.db = db
        self.clients: list[tuple[str, httpx.AsyncClient]] = [("direct", self._new_client())]
        for index, proxy_url in enumerate(config.PARSER_PROXY_URLS, 1):
            try:
                self.clients.append((f"proxy-{index}", self._new_client(proxy_url)))
            except Exception as exc:
                logger.error("Parser proxy-%s could not be initialized: %s", index, exc)
        self.client = self.clients[0][1]
        self.telegram_diagnostics: list[dict] = []

    @staticmethod
    def _new_client(proxy_url: str | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=httpx.Timeout(25.0, connect=10.0),
            follow_redirects=True,
            limits=httpx.Limits(max_connections=6, max_keepalive_connections=3),
            proxy=proxy_url,
            trust_env=False,
        )

    async def close(self) -> None:
        for _, client in self.clients:
            await client.aclose()

    async def get(self, url: str, params: dict | None = None) -> httpx.Response:
        await asyncio.sleep(config.PARSER_DELAY_SECONDS + random.uniform(0.05, 0.35))
        last_error: Exception | None = None
        for label, client in self.clients:
            try:
                response = await client.get(
                    url,
                    params=params,
                    headers={"User-Agent": random.choice(USER_AGENTS), "Accept-Language": "ru,en;q=0.8"},
                )
                response.raise_for_status()
                if label != "direct":
                    logger.info("Source reached through %s: %s", label, urlparse(url).netloc)
                return response
            except Exception as exc:
                last_error = exc
                logger.debug("Request through %s failed for %s: %s", label, urlparse(url).netloc, exc)
        raise last_error or RuntimeError(f"No request channels available for {url}")

    async def collect_comments(self, article: dict) -> dict:
        article_url = article["url"]
        host = urlparse(article_url).netloc.lower().removeprefix("www.")
        if host == "t.me":
            return {"status": "unsupported", "comments": [], "total": 0}
        try:
            if host == "habr.com":
                comments_url = self._habr_comments_url(article_url)
                if not comments_url:
                    return {"status": "unsupported", "comments": [], "total": 0}
                response = await self.get(comments_url)
                comments, total = self._habr_comments(response.text, article_url)
                return {"status": "ok", "comments": comments, "total": total}
            return await self._wordpress_comments(article_url)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in {400, 401, 403, 404}:
                return {"status": "unsupported", "comments": [], "total": 0}
            raise

    @staticmethod
    def _habr_comments_url(article_url: str) -> str | None:
        parts = urlsplit(article_url)
        path = re.sub(r"/comments/?$", "/", parts.path)
        if not re.search(r"/(?:articles|post|company/[^/]+/blog)/\d+/?$", path):
            return None
        return urlunsplit((parts.scheme, parts.netloc, path.rstrip("/") + "/comments/", "", ""))

    @staticmethod
    def _public_comment_url(value: str, fallback: str) -> str:
        parsed = urlparse(value or "")
        return value if parsed.scheme in {"http", "https"} and parsed.netloc else fallback

    def _habr_comments(self, text: str, article_url: str) -> tuple[list[dict], int]:
        soup = BeautifulSoup(text, "html.parser")
        nodes = soup.select("[data-comment-body]") or soup.select(".comment_item")
        article_base = self._habr_comments_url(article_url) or article_url
        article_base = re.sub(r"/comments/?$", "/", article_base)
        comments: list[dict] = []
        seen: set[str] = set()
        latest_at_level: dict[int, str] = {}
        for node in nodes:
            external_id = str(node.get("data-comment-body") or node.get("id") or "").strip()
            external_id = re.sub(r"^(?:comment[_-])", "", external_id)
            body = node.select_one(".tm-comment__body-content, .message.html_format, .message, .comment__message")
            comment_text = clean_html(str(body))[:10000] if body else ""
            if not external_id or not comment_text or external_id in seen:
                continue
            seen.add(external_id)
            author = node.select_one(".tm-user-info__username, .comment-item__username, .comment__username, .username")
            time_node = node.select_one("time[datetime], time[title]")
            published = parse_date((time_node.get("datetime") or time_node.get("title")) if time_node else None)
            level = 0
            for class_name in node.get("class", []):
                match = re.search(r"indent_l-(\d+)", class_name)
                if match:
                    level = int(match.group(1))
                    break
            parent_id = latest_at_level.get(level - 1, "") if level > 0 else ""
            latest_at_level[level] = external_id
            for old_level in [key for key in latest_at_level if key > level]:
                latest_at_level.pop(old_level, None)
            fallback = f"{article_base}#comment_{external_id}"
            link = node.select_one(".tm-comment-thread__comment-link[href], a[href*='#comment']")
            href = urljoin(article_base, link.get("href", "")) if link else fallback
            comments.append({
                "external_id": external_id,
                "author_name": clean_html(author.get_text(" ", strip=True))[:160] if author else "",
                "text": comment_text,
                "url": self._public_comment_url(href, fallback),
                "published_at": published,
                "parent_external_id": parent_id,
            })
        comments.sort(key=lambda item: item["published_at"] or "", reverse=True)
        count_node = soup.select_one(".tm-comments-wrapper__comments-count")
        count_match = re.search(r"\d+", count_node.get_text(" ", strip=True)) if count_node else None
        total = int(count_match.group()) if count_match else len(comments)
        return comments[:config.COMMENT_LIMIT], total

    async def _wordpress_comments(self, article_url: str) -> dict:
        article_response = await self.get(article_url)
        api_base, post_id = self._wordpress_discovery(article_response.text, str(article_response.url))
        if not api_base or not post_id:
            return {"status": "unsupported", "comments": [], "total": 0}
        article_host = urlparse(str(article_response.url)).netloc.lower().removeprefix("www.")
        api_host = urlparse(api_base).netloc.lower().removeprefix("www.")
        if urlparse(api_base).scheme not in {"http", "https"} or not api_host or api_host != article_host:
            return {"status": "unsupported", "comments": [], "total": 0}
        parts = urlsplit(api_base)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        if "rest_route" in query:
            query["rest_route"] = "/wp/v2/comments"
            endpoint = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))
        else:
            endpoint = urljoin(api_base.rstrip("/") + "/", "wp/v2/comments")
        response = await self.get(endpoint, params={
            "post": post_id,
            "per_page": config.COMMENT_LIMIT,
            "order": "desc",
            "orderby": "date_gmt",
            "_fields": "id,author_name,content,date_gmt,link,parent",
        })
        payload = response.json()
        if not isinstance(payload, list):
            raise ValueError("WordPress comments response is not a list")
        comments = []
        for item in payload:
            external_id = str(item.get("id") or "").strip()
            raw_content = item.get("content", {})
            rendered = raw_content.get("rendered", "") if isinstance(raw_content, dict) else str(raw_content)
            comment_text = clean_html(rendered)[:10000]
            if not external_id or not comment_text:
                continue
            fallback = f"{article_url.split('#', 1)[0]}#comment-{external_id}"
            parent = str(item.get("parent") or "").strip()
            comments.append({
                "external_id": external_id,
                "author_name": clean_html(str(item.get("author_name") or ""))[:160],
                "text": comment_text,
                "url": self._public_comment_url(str(item.get("link") or ""), fallback),
                "published_at": parse_date(item.get("date_gmt")),
                "parent_external_id": "" if parent == "0" else parent,
            })
        try:
            total = int(response.headers.get("X-WP-Total", len(comments)))
        except (TypeError, ValueError):
            total = len(comments)
        return {"status": "ok", "comments": comments[:config.COMMENT_LIMIT], "total": max(0, total)}

    @staticmethod
    def _wordpress_discovery(text: str, article_url: str) -> tuple[str, str]:
        soup = BeautifulSoup(text, "html.parser")
        api_base = ""
        post_id = ""
        for link in soup.select("link[href]"):
            rel = link.get("rel", [])
            rel_values = rel if isinstance(rel, list) else str(rel).split()
            href = link.get("href", "")
            if "https://api.w.org/" in rel_values:
                api_base = urljoin(article_url, href)
            if "shortlink" in rel_values:
                post_id = (parse_qs(urlparse(urljoin(article_url, href)).query).get("p") or [""])[0]
        if not post_id:
            candidates = ([soup.body] if soup.body else []) + soup.select("article")
            for node in candidates:
                classes = " ".join(node.get("class", []))
                match = re.search(r"(?:^|\s)postid-(\d+)(?:\s|$)", classes) or re.search(r"(?:^|\s)post-(\d+)(?:\s|$)", classes)
                if match:
                    post_id = match.group(1)
                    break
        return api_base, post_id

    async def collect(self, backfill: bool = False) -> list[dict]:
        articles: dict[str, dict] = {}
        self.telegram_diagnostics = []

        def add(items: list[dict | None]) -> None:
            for item in items:
                if item:
                    articles.setdefault(item["url"], item)

        for source_info in SOURCES:
            try:
                add(await self._collect_source(source_info, backfill))
            except Exception as exc:
                logger.warning("Source failed %s: %s", source_info["name"], exc)
                if source_info["kind"] == "telegram":
                    self.telegram_diagnostics.append({
                        "source": source_info["name"],
                        "status": "error",
                        "url": source_info["url"],
                        "error_type": type(exc).__name__,
                        "error": str(exc)[:500],
                    })

        if backfill:
            for query in SEARCH_QUERIES:
                await self._backfill_habr(query, articles)
            for section in VC_SECTIONS:
                await self._backfill_vc(section, articles)
        else:
            for query in SEARCH_QUERIES:
                try:
                    add(await self._habr_search(query, 1))
                except Exception as exc:
                    logger.warning("Habr update failed for %s: %s", query, exc)

        unique_titles: dict[str, dict] = {}
        for article in articles.values():
            unique_titles.setdefault(title_key(article["title"]), article)
        return sorted(unique_titles.values(), key=lambda item: item["published_at"], reverse=True)

    @staticmethod
    def _page_url(source_info: dict, page: int) -> str:
        base = source_info["url"]
        if "{page}" in base:
            return base.format(page=page)
        if page == 1:
            return base
        parts = urlsplit(base)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        query["slice" if source_info["kind"] == "tilda_feed" else "page"] = str(page)
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))

    async def _collect_source(self, source_info: dict, backfill: bool) -> list[dict | None]:
        if source_info["kind"] == "telegram":
            return await self._collect_telegram(source_info)
        collected: list[dict | None] = []
        max_pages = config.BACKFILL_MAX_PAGES if backfill and source_info["kind"] != "rss" else 1
        for page in range(1, max_pages + 1):
            response = await self.get(self._page_url(source_info, page))
            items: list[dict | None] = []
            old_found = False
            feed_found = False
            if source_info["kind"] == "tilda_feed":
                items, old_found = self._tilda_feed_items(response.json(), source_info)
                feed_found = True
            elif source_info["kind"] in {"rss", "auto"}:
                parsed = feedparser.parse(response.content)
                feed_found = bool(parsed.entries)
                if feed_found:
                    items, old_found = self._feed_items(parsed, source_info)
                elif page == 1 and source_info["kind"] == "auto":
                    feed_url = self._discover_feed(response)
                    if feed_url and feed_url != response.url.__str__():
                        try:
                            feed_response = await self.get(feed_url)
                            parsed = feedparser.parse(feed_response.content)
                            feed_found = bool(parsed.entries)
                            if feed_found:
                                items, old_found = self._feed_items(parsed, source_info)
                        except Exception as exc:
                            logger.info("Discovered feed failed for %s: %s", source_info["name"], exc)
            if not feed_found:
                items, old_found = self._html_items(response.text, source_info)
                if page == 1:
                    await self._enrich_html_items(items, source_info)
            collected.extend(items)
            if old_found or not items:
                break
        return collected

    async def _collect_telegram(self, source_info: dict) -> list[dict | None]:
        direct_response = None
        direct_items: list[dict | None] = []
        direct_error = ""
        try:
            direct_response = await self.get(source_info["url"])
            direct_items, _ = self._telegram_items(direct_response.text, source_info)
            if any(item is not None for item in direct_items):
                self._record_telegram_response(direct_response, source_info, direct_items)
                return direct_items
            direct_error = "Прямой ответ не содержит публикаций с датой и текстом"
        except Exception as exc:
            direct_error = f"{type(exc).__name__}: {str(exc)[:400]}"

        if config.TELEGRAM_RSS_BRIDGE_URL:
            channel = urlparse(source_info["url"]).path.strip("/").split("/")[-1]
            try:
                response = await self.get(
                    config.TELEGRAM_RSS_BRIDGE_URL,
                    params={
                        "action": "display",
                        "bridge": "Telegram",
                        "username": channel,
                        "format": "Atom",
                    },
                )
                parsed = feedparser.parse(response.content)
                items, _ = self._feed_items(parsed, source_info)
                self._record_telegram_response(
                    response, source_info, items, via="rss-bridge", parsed=parsed,
                    direct_error=direct_error,
                )
                return items
            except Exception as exc:
                self._record_telegram_error(
                    source_info, "rss-bridge", exc, direct_error=direct_error,
                )
                return []

        if direct_response is not None:
            self._record_telegram_response(direct_response, source_info, direct_items)
        else:
            self._record_telegram_error(source_info, "direct", RuntimeError(direct_error))
        return direct_items

    def _feed_items(self, parsed, source_info: dict) -> tuple[list[dict | None], bool]:
        items = []
        old_found = False
        for entry in parsed.entries:
            published = entry_date(entry)
            if published and not allowed_date(published):
                old_found = True
                continue
            content_parts = entry.get("content", [])
            raw_content = "\n".join(part.get("value", "") for part in content_parts)
            summary = structured_html_text(entry.get("summary", ""))
            content = structured_html_text(raw_content) or summary
            items.append(make_article(
                entry.get("link", ""), entry.get("title", ""), source_info["name"], published,
                summary, content, source_info=source_info,
                image_url=entry_image(entry, raw_content, entry.get("link", "")),
            ))
        return items, old_found

    def _tilda_feed_items(self, payload: dict, source_info: dict) -> tuple[list[dict | None], bool]:
        items = []
        old_found = False
        for post in payload.get("posts", []):
            published = parse_date(post.get("published") or post.get("date"))
            if published and not allowed_date(published):
                old_found = True
                continue
            summary = structured_html_text(post.get("descr") or post.get("text") or "")
            content = structured_html_text(post.get("text") or "") or summary
            items.append(make_article(
                post.get("url") or post.get("directlink") or "", post.get("title", ""), source_info["name"],
                published, summary, content, source_info=source_info,
                image_url=post.get("photo") or post.get("image") or post.get("thumb") or "",
            ))
        return items, old_found

    def _store_telegram_diagnostic(self, source_info: dict, **details) -> None:
        self.telegram_diagnostics = [
            item for item in self.telegram_diagnostics if item["source"] != source_info["name"]
        ]
        self.telegram_diagnostics.append({"source": source_info["name"], **details})

    def _record_telegram_response(
        self, response: httpx.Response, source_info: dict, items: list[dict | None],
        *, via: str = "direct", parsed=None, direct_error: str = "",
    ) -> None:
        soup = BeautifulSoup(response.text, "html.parser") if parsed is None else None
        valid_posts = sum(item is not None for item in items)
        details = {
            "status": "ok" if valid_posts else "empty",
            "via": via,
            "http_status": response.status_code,
            "url": diagnostic_url(response.url),
            "bytes": len(response.content),
            "title": (
                parsed.feed.get("title", "")[:160] if parsed is not None
                else soup.title.get_text(" ", strip=True)[:160] if soup.title else ""
            ),
            "post_nodes": len(parsed.entries) if parsed is not None else len(soup.select(".tgme_widget_message[data-post]")),
            "text_nodes": len(parsed.entries) if parsed is not None else len(soup.select(".tgme_widget_message_text")),
            "valid_posts": valid_posts,
        }
        if direct_error:
            details["direct_error"] = direct_error
        self._store_telegram_diagnostic(source_info, **details)

    def _record_telegram_error(
        self, source_info: dict, via: str, error: Exception, *, direct_error: str = "",
    ) -> None:
        details = {
            "status": "error",
            "via": via,
            "url": diagnostic_url(
                config.TELEGRAM_RSS_BRIDGE_URL if via == "rss-bridge" else source_info["url"]
            ),
            "error_type": type(error).__name__,
            "error": str(error)[:500],
            "valid_posts": 0,
        }
        if direct_error:
            details["direct_error"] = direct_error
        self._store_telegram_diagnostic(source_info, **details)

    def _telegram_items(self, text: str, source_info: dict) -> tuple[list[dict | None], bool]:
        soup = BeautifulSoup(text, "html.parser")
        items: list[dict | None] = []
        old_found = False
        for post in soup.select(".tgme_widget_message[data-post]"):
            text_node = post.select_one(".tgme_widget_message_text")
            time_node = post.select_one(".tgme_widget_message_date time[datetime], time[datetime]")
            if not text_node or not time_node:
                continue
            published = parse_date(time_node.get("datetime"))
            if published and not allowed_date(published):
                old_found = True
                continue
            lines = [line.strip() for line in text_node.get_text("\n", strip=True).splitlines() if line.strip()]
            content = structured_html_text(str(text_node))
            if not lines or not content:
                continue
            title = lines[0][:180]
            post_path = post.get("data-post", "").strip().lstrip("/")
            url = f"https://t.me/{post_path}" if post_path else ""
            items.append(make_article(
                url, title, source_info["name"], published, compact_preview(content), content,
                source_info=source_info, image_url=node_image(post, url),
            ))
        return items, old_found

    @staticmethod
    def _discover_feed(response: httpx.Response) -> str | None:
        soup = BeautifulSoup(response.text, "html.parser")
        for link in soup.select("link[rel~='alternate'][href]"):
            mime = (link.get("type") or "").lower()
            if "rss" in mime or "atom" in mime or "xml" in mime:
                return urljoin(str(response.url), link["href"])
        return None

    @staticmethod
    def _listing_soup(text: str):
        soup = BeautifulSoup(text, "html.parser")
        noise = (
            "script, style, noscript, svg, nav, header, footer, aside, form, "
            "[role='navigation'], [role='banner'], [role='contentinfo'], "
            ".menu, .navbar, .navigation, .breadcrumb, .breadcrumbs, .cookie, .cookies"
        )
        for element in soup.select(noise):
            element.decompose()
        return soup

    @staticmethod
    def _card_summary(container, title: str) -> str:
        if not container:
            return ""
        soup = BeautifulSoup(str(container), "html.parser")
        for element in soup.select(
            "h1, h2, h3, h4, time, [itemprop='datePublished'], [itemprop='headline'], "
            ".date, .news-date, .news-item-date, .news-title, .article-title, .card-title, .entry-title"
        ):
            element.decompose()
        summary = structured_html_text(str(soup))
        lines = [line for line in summary.split("\n") if line.strip() and not date_only_text(line)]
        summary = "\n".join(lines)
        if title and summary.casefold().startswith(title.casefold()):
            summary = summary[len(title):].lstrip(" .:;—–-\n")
        return compact_preview(summary)

    def _html_items(self, text: str, source_info: dict) -> tuple[list[dict | None], bool]:
        soup = self._listing_soup(text)
        items: list[dict | None] = []
        seen_urls: set[str] = set()
        seen_titles: set[str] = set()
        old_found = False
        base_host = urlparse(source_info["url"]).netloc.lower().removeprefix("www.")

        def add(link, container, published: str) -> None:
            url = urljoin(source_info["url"], link.get("href", "")).split("#", 1)[0]
            title = card_link_title(link)
            key = title_key(title)
            if url in seen_urls or not key or key in seen_titles:
                return
            seen_urls.add(url)
            seen_titles.add(key)
            summary = self._card_summary(container, title)
            items.append(make_article(
                url, title, source_info["name"], published, summary,
                source_info=source_info, image_url=node_image(container, url),
            ))

        for time_node in soup.select("time, [itemprop='datePublished'][content]"):
            raw_date = time_node.get("datetime") or time_node.get("content") or time_node.get_text(" ", strip=True)
            published = parse_date(raw_date)
            if not published:
                continue
            if not allowed_date(published):
                old_found = True
                continue
            selected_link, container = self._card_link(time_node, source_info["url"], base_host)
            if selected_link:
                add(selected_link, container, published)

        for link in soup.select("a[href]")[:1200]:
            if not NewsParser._eligible_link(link, source_info["url"], base_host):
                continue
            url = urljoin(source_info["url"], link.get("href", "")).split("#", 1)[0]
            if url in seen_urls:
                continue
            container = link
            published = None
            for _ in range(6):
                if not container.parent or container.name == "body":
                    break
                container = container.parent
                candidate_text = " ".join(container.get_text(" ", strip=True).split())[:4000]
                published = parse_date(candidate_text)
                if not published:
                    continue
                candidates = container.select("h1 a[href], h2 a[href], h3 a[href], h4 a[href]") or [link]
                valid = [candidate for candidate in candidates if NewsParser._eligible_link(candidate, source_info["url"], base_host)]
                unique_urls = {urljoin(source_info["url"], candidate.get("href", "")).split("#", 1)[0] for candidate in valid}
                if len(unique_urls) > 1:
                    published = None
                break
            if not published:
                continue
            if not allowed_date(published):
                old_found = True
                continue
            add(link, container, published)
        return items, old_found

    @staticmethod
    def _eligible_link(link, base_url: str, base_host: str) -> bool:
        href = (link.get("href") or "").strip()
        title = clean_article_title(link.get_text(" ", strip=True))
        if len(title) < 18 or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            return False
        if re.search(r"политик[аи]\s+конфиденциальности|дополнительные\s+услуги|личный\s+кабинет|оплатить|пользовательское\s+соглашение", title, re.I):
            return False
        absolute = urljoin(base_url, href)
        parsed = urlparse(absolute)
        host = parsed.netloc.lower().removeprefix("www.")
        if parsed.scheme not in {"http", "https"} or host != base_host:
            return False
        if absolute.rstrip("/") == base_url.rstrip("/"):
            return False
        return not re.search(
            r"/(?:tags?|categories?|authors?|users?|topics?|about|contacts?|privacy|policy|cookies?|login|register|members|sitemap|services?|uslugi|dopolnitelnye-uslugi)(?:/|$|[.-])",
            parsed.path,
            re.I,
        )

    @staticmethod
    def _card_link(time_node, base_url: str, base_host: str):
        container = time_node
        for _ in range(7):
            if not container.parent or container.name == "body":
                break
            container = container.parent
            candidates = container.select("h1 a[href], h2 a[href], h3 a[href], h4 a[href]") or container.select("a[href]")
            valid = [link for link in candidates if NewsParser._eligible_link(link, base_url, base_host)]
            unique_urls = {urljoin(base_url, link.get("href", "")).split("#", 1)[0] for link in valid}
            if valid and len(unique_urls) == 1 and len(container.select("time")) <= 1:
                return valid[0], container
        return None, None

    async def _enrich_html_items(self, items: list[dict | None], source_info: dict) -> None:
        base_host = urlparse(source_info["url"]).netloc.lower().removeprefix("www.")
        enriched = 0
        candidates = [item for item in items if item]
        candidates.sort(key=lambda item: 0 if needs_article_enrichment(item.get("summary", "")) else 1)
        for item in candidates:
            if enriched >= config.HTML_ARTICLE_ENRICH_LIMIT:
                break
            if urlparse(item["url"]).netloc.lower().removeprefix("www.") != base_host:
                continue
            enriched += 1
            try:
                response = await self.get(item["url"])
                content, image = self._article_details(response.text, item["url"])
                if image and not item.get("image_url"):
                    item["image_url"] = image
                if len(content) >= 40:
                    item["content_text"] = content
                    item["replace_content"] = True
                    item["summary"] = compact_preview(content)
                    result = classify(item["title"], item["summary"], content)
                    item["content_type"] = result["content_type"]
                    item["tags"] = result["tags"]
            except Exception as exc:
                logger.info("Article enrichment failed for %s: %s", item["url"], type(exc).__name__)

    @staticmethod
    def _article_details(text: str, article_url: str) -> tuple[str, str]:
        soup = NewsParser._listing_soup(text)
        meta = soup.select_one("meta[property='og:image'][content], meta[name='og:image'][content], meta[name='twitter:image'][content]")
        image = public_image_url(meta.get("content", "") if meta else "", article_url)
        root = soup.select_one(
            "[itemprop='articleBody'], .news-content, main.page-content .white-box .typography, "
            "article .entry-content, article .article-content, article .news-detail, article .detail_text, "
            "article .detail-text, main article, article"
        )
        content = structured_html_text(str(root)) if root else ""
        if len(content) < 40:
            content = ""
        return content, image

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
        response = await self.get(
            "https://habr.com/ru/rss/search/",
            params={
                "q": query, "target_type": "posts", "order_by": "date",
                "hl": "ru", "fl": "ru", "page": page,
            },
        )
        parsed = feedparser.parse(response.content)
        source_info = {"name": "Хабр — поиск", "country": "RU", "language": "ru", "scope": "russia"}
        items, _ = self._feed_items(parsed, source_info)
        return items

    async def _backfill_vc(self, section: str, articles: dict[str, dict]) -> None:
        source_info = {"country": "RU", "language": "ru", "scope": "russia"}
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
                published = parse_date(time_node.get("datetime", ""))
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
                    selected_link.get_text(" ", strip=True), f"VC.ru — {section}", published,
                    container.get_text(" ", strip=True)[:1200], source_info=source_info,
                )
                if item:
                    articles.setdefault(item["url"], item)
                    found += 1
            if found == 0:
                break
