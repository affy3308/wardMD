import html
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from app.article_text import display_preview
from app.classifier import classify, title_key


STORED_SERVICE_TITLES = {
    "политика конфиденциальности", "дополнительные услуги", "личный кабинет", "оплатить",
    "пользовательское соглашение", "новости", "о компании", "контакты", "вакансии",
    "документы", "для бизнеса", "помощь", "подключиться", "подключение", "техподдержка",
    "интернет", "телевидение", "акции", "умный двор",
}
STORED_SERVICE_PATH = re.compile(
    r"/(?:about|contacts?|privacy|policy|cookies?|login|register|members|sitemap|services?|uslugi|dopolnitelnye-uslugi)(?:/|$|[.-])",
    re.I,
)
TRANSLATION_REFRESH_VERSION = "pdf-glossary-v1"
PARSER_REFRESH_VERSION = "compact-text-previews-v1"
TRANSLATION_REFRESH_TERMS = re.compile(
    r"(?<![0-9A-Za-z])(?:ZX Evolution|ZX Spectrum|Raspberry Pi|Home Assistant|MajorDoMo|Arduino|ESP32|ESP8266|Rust|MQTT|Modbus|KNX|Zigbee|Z-Wave|LoRaWAN|BACnet|Linux|Docker|PropTech|BMS|SCADA|IoT|API|SDK|Ported\s+to)(?![0-9A-Za-z])",
    re.I,
)


def clean_stored_title(value: str) -> str:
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


def stored_service_page(title: str, url: str) -> bool:
    normalized = clean_stored_title(title).casefold()
    return normalized in STORED_SERVICE_TITLES or bool(STORED_SERVICE_PATH.search(urlparse(url).path))


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self.init()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def init(self) -> None:
        with self.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS articles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    title_key TEXT NOT NULL UNIQUE,
                    source TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    content_text TEXT NOT NULL DEFAULT '',
                    content_type TEXT NOT NULL CHECK(content_type IN ('industry', 'ux')),
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    country TEXT NOT NULL DEFAULT 'RU',
                    language TEXT NOT NULL DEFAULT 'ru',
                    scope TEXT NOT NULL DEFAULT 'russia',
                    title_ru TEXT NOT NULL DEFAULT '',
                    summary_ru TEXT NOT NULL DEFAULT '',
                    content_text_ru TEXT NOT NULL DEFAULT '',
                    translation_status TEXT NOT NULL DEFAULT 'not_required',
                    translation_error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS fetch_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    found_count INTEGER NOT NULL DEFAULT 0,
                    inserted_count INTEGER NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(articles)")}
            additions = {
                "country": "TEXT NOT NULL DEFAULT 'RU'",
                "language": "TEXT NOT NULL DEFAULT 'ru'",
                "scope": "TEXT NOT NULL DEFAULT 'russia'",
                "title_ru": "TEXT NOT NULL DEFAULT ''",
                "summary_ru": "TEXT NOT NULL DEFAULT ''",
                "content_text_ru": "TEXT NOT NULL DEFAULT ''",
                "translation_status": "TEXT NOT NULL DEFAULT 'not_required'",
                "translation_error": "TEXT NOT NULL DEFAULT ''",
                "comment_count": "INTEGER NOT NULL DEFAULT 0",
                "comments_updated_at": "TEXT",
                "comments_status": "TEXT NOT NULL DEFAULT 'pending'",
                "image_url": "TEXT NOT NULL DEFAULT ''",
            }
            for name, definition in additions.items():
                if name not in columns:
                    connection.execute(f"ALTER TABLE articles ADD COLUMN {name} {definition}")
            connection.executescript(
                """
                CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published_at DESC);
                CREATE INDEX IF NOT EXISTS idx_articles_type ON articles(content_type, published_at DESC);
                CREATE INDEX IF NOT EXISTS idx_articles_scope ON articles(scope, published_at DESC);
                CREATE INDEX IF NOT EXISTS idx_articles_source ON articles(source, published_at DESC);
                CREATE INDEX IF NOT EXISTS idx_articles_translation ON articles(translation_status, updated_at);
                CREATE INDEX IF NOT EXISTS idx_articles_comments ON articles(comments_status, comments_updated_at, published_at DESC);
                CREATE TABLE IF NOT EXISTS comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
                    external_id TEXT NOT NULL,
                    author_name TEXT NOT NULL DEFAULT '',
                    text TEXT NOT NULL,
                    url TEXT NOT NULL DEFAULT '',
                    published_at TEXT,
                    parent_external_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(article_id, external_id)
                );
                CREATE INDEX IF NOT EXISTS idx_comments_article ON comments(article_id, published_at DESC, id DESC);
                """
            )

    @staticmethod
    def _article(row: sqlite3.Row) -> dict:
        item = dict(row)
        item["tags"] = json.loads(item.pop("tags_json", "[]"))
        return item

    def is_empty(self) -> bool:
        with self.connect() as connection:
            return connection.execute("SELECT NOT EXISTS(SELECT 1 FROM articles)").fetchone()[0] == 1

    def save_articles(self, articles: list[dict]) -> tuple[int, int]:
        inserted = 0
        now = utc_now()
        with self.connect() as connection:
            for article in articles:
                key = title_key(article["title"])
                if not key:
                    continue
                scope = article.get("scope") or ("russia" if article.get("country", "RU") == "RU" else "international")
                summary = display_preview(article.get("summary", ""), article.get("content_text", ""))
                language = article.get("language", "ru")
                status = article.get("translation_status") or ("not_required" if language == "ru" else "pending")
                cursor = connection.execute(
                    """
                    INSERT INTO articles(
                        url, title, title_key, source, published_at, summary, content_text,
                        content_type, tags_json, country, language, scope, title_ru, summary_ru,
                        content_text_ru, translation_status, translation_error, image_url, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT DO NOTHING
                    """,
                    (
                        article["url"], article["title"].strip(), key, article["source"], article["published_at"],
                        summary, article.get("content_text", ""), article["content_type"],
                        json.dumps(article.get("tags", []), ensure_ascii=False), article.get("country", "RU"),
                        language, scope, article.get("title_ru", ""), article.get("summary_ru", ""),
                        article.get("content_text_ru", ""), status, article.get("translation_error", ""),
                        article.get("image_url", ""), now, now,
                    ),
                )
                inserted += max(cursor.rowcount, 0)
                if cursor.rowcount == 0:
                    existing = connection.execute(
                        "SELECT id, title, title_key FROM articles WHERE url=? OR title_key=? LIMIT 1",
                        (article["url"], key),
                    ).fetchone()
                    if not existing:
                        continue
                    stored_title = article["title"].strip()
                    stored_key = key
                    key_owner = connection.execute(
                        "SELECT id FROM articles WHERE title_key=? AND id<>?", (key, existing["id"])
                    ).fetchone()
                    if key_owner:
                        stored_title = existing["title"]
                        stored_key = existing["title_key"]
                    connection.execute(
                        """
                        UPDATE articles SET title=?, title_key=?, source=?, published_at=?,
                            summary=CASE WHEN ?<>'' THEN ? ELSE summary END, country=?, language=?, scope=?,
                            content_text=CASE
                                WHEN ? AND ?<>'' THEN ?
                                WHEN length(?) > length(content_text) THEN ?
                                ELSE content_text
                            END,
                            content_type=?, tags_json=?, image_url=CASE WHEN ?<>'' THEN ? ELSE image_url END, updated_at=?
                        WHERE id=?
                        """,
                        (
                            stored_title, stored_key, article["source"], article["published_at"], summary, summary,
                            article.get("country", "RU"), language, scope,
                            bool(article.get("replace_content")), article.get("content_text", ""), article.get("content_text", ""),
                            article.get("content_text", ""), article.get("content_text", ""), article["content_type"],
                            json.dumps(article.get("tags", []), ensure_ascii=False),
                            article.get("image_url", ""), article.get("image_url", ""), now, existing["id"],
                        ),
                    )
            connection.commit()
        return len(articles), inserted

    def list_articles(self, filters: dict) -> dict:
        clauses = ["1=1"]
        params: list = []
        if filters.get("scope") in {"russia", "international"}:
            clauses.append("scope = ?")
            params.append(filters["scope"])
        if filters.get("from_date"):
            clauses.append("published_at >= ?")
            params.append(filters["from_date"])
        if filters.get("to_date"):
            clauses.append("published_at < ?")
            params.append(filters["to_date"])
        raw_content_types = filters.get("content_type", []) or []
        if isinstance(raw_content_types, str):
            raw_content_types = [raw_content_types]
        content_types = list(dict.fromkeys(
            value for value in raw_content_types if value in {"industry", "ux", "hobby"}
        ))
        if content_types:
            regular_types = [value for value in content_types if value != "hobby"]
            type_clauses = []
            if regular_types:
                type_clauses.append(f"content_type IN ({','.join('?' for _ in regular_types)})")
                params.extend(regular_types)
            if "hobby" in content_types:
                type_clauses.append("EXISTS (SELECT 1 FROM json_each(articles.tags_json) WHERE json_each.value = 'ретро_и_хобби')")
            clauses.append("(" + " OR ".join(type_clauses) + ")")
        raw_sources = filters.get("source", []) or []
        if isinstance(raw_sources, str):
            raw_sources = [raw_sources]
        sources = list(dict.fromkeys(str(value).strip() for value in raw_sources if str(value).strip()))
        if sources:
            clauses.append(f"source IN ({','.join('?' for _ in sources)})")
            params.extend(sources)
        raw_excluded_sources = filters.get("exclude_source", []) or []
        if isinstance(raw_excluded_sources, str):
            raw_excluded_sources = [raw_excluded_sources]
        excluded_sources = list(dict.fromkeys(str(value).strip() for value in raw_excluded_sources if str(value).strip()))
        if excluded_sources:
            clauses.append(f"source NOT IN ({','.join('?' for _ in excluded_sources)})")
            params.extend(excluded_sources)
        raw_tags = filters.get("tag", []) or []
        if isinstance(raw_tags, str):
            raw_tags = [raw_tags]
        tags = list(dict.fromkeys(str(value).strip() for value in raw_tags if str(value).strip()))
        if tags:
            tag_clauses = []
            for value in tags:
                tag_clauses.append("EXISTS (SELECT 1 FROM json_each(articles.tags_json) WHERE json_each.value = ?)")
                params.append(value)
            clauses.append("(" + " OR ".join(tag_clauses) + ")")
        if filters.get("q"):
            clauses.append("(title LIKE ? OR summary LIKE ? OR content_text LIKE ? OR title_ru LIKE ? OR summary_ru LIKE ? OR content_text_ru LIKE ?)")
            query = f"%{filters['q'].strip()}%"
            params.extend((query, query, query, query, query, query))
        if filters.get("ids") is not None:
            ids = filters["ids"]
            if not ids:
                clauses.append("1=0")
            else:
                clauses.append(f"id IN ({','.join('?' for _ in ids)})")
                params.extend(ids)
        where = " AND ".join(clauses)
        page = max(1, int(filters.get("page", 1)))
        page_size = min(100, max(10, int(filters.get("page_size", 40))))
        with self.connect() as connection:
            total = connection.execute(f"SELECT COUNT(*) FROM articles WHERE {where}", params).fetchone()[0]
            rows = connection.execute(
                f"""SELECT id, url, title, title_ru, source, published_at, summary, summary_ru, content_text, content_text_ru,
                           content_type, tags_json, country, language, scope, translation_status,
                           comment_count, comments_updated_at, comments_status, image_url
                    FROM articles WHERE {where}
                    ORDER BY published_at DESC, id DESC LIMIT ? OFFSET ?""",
                (*params, page_size, (page - 1) * page_size),
            ).fetchall()
        items = []
        for row in rows:
            item = self._article(row)
            item["summary"] = display_preview(item["summary"], item.pop("content_text", ""))
            item["summary_ru"] = display_preview(item["summary_ru"], item.pop("content_text_ru", ""))
            items.append(item)
        return {"items": items, "total": total, "page": page, "page_size": page_size}

    def comment_candidates(self, limit: int = 30) -> list[dict]:
        limit = max(1, min(100, int(limit)))
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT id, url, title, source, published_at, comments_status
                   FROM articles
                   WHERE comments_status<>'unsupported' AND url NOT LIKE 'https://t.me/%'
                   ORDER BY CASE WHEN comments_updated_at IS NULL THEN 0 ELSE 1 END,
                            CASE WHEN url LIKE 'https://habr.com/%' THEN 0 ELSE 1 END,
                            comments_updated_at, published_at DESC, id DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_comments(self, article_id: int, comments: list[dict], total: int | None = None, limit: int = 10) -> int:
        limit = max(1, min(10, int(limit)))
        selected = [
            comment for comment in comments
            if str(comment.get("external_id") or "").strip() and str(comment.get("text") or "").strip()
        ][:limit]
        now = utc_now()
        with self.connect() as connection:
            for comment in selected:
                external_id = str(comment.get("external_id") or "").strip()
                text = str(comment.get("text") or "").strip()
                if not external_id or not text:
                    continue
                connection.execute(
                    """INSERT INTO comments(
                           article_id, external_id, author_name, text, url, published_at,
                           parent_external_id, created_at, updated_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(article_id, external_id) DO UPDATE SET
                           author_name=excluded.author_name, text=excluded.text, url=excluded.url,
                           published_at=excluded.published_at, parent_external_id=excluded.parent_external_id,
                           updated_at=excluded.updated_at""",
                    (
                        article_id, external_id[:160], str(comment.get("author_name") or "")[:160],
                        text[:10000], str(comment.get("url") or "")[:2000], comment.get("published_at"),
                        str(comment.get("parent_external_id") or "")[:160], now, now,
                    ),
                )
            count = max(0, int(total)) if total is not None else len(selected)
            connection.execute(
                """UPDATE articles SET comment_count=?, comments_status='ok', comments_updated_at=?
                   WHERE id=?""",
                (count, now, article_id),
            )
            connection.commit()
        return len(selected)

    def mark_comments(self, article_id: int, status: str) -> None:
        if status not in {"unsupported", "error"}:
            raise ValueError("Unsupported comments status")
        with self.connect() as connection:
            connection.execute(
                "UPDATE articles SET comments_status=?, comments_updated_at=? WHERE id=?",
                (status, utc_now(), article_id),
            )

    def list_comments(self, article_id: int, limit: int = 10) -> dict | None:
        limit = max(1, min(10, int(limit)))
        with self.connect() as connection:
            article = connection.execute(
                "SELECT id, comment_count, comments_updated_at, comments_status FROM articles WHERE id=?",
                (article_id,),
            ).fetchone()
            if not article:
                return None
            rows = connection.execute(
                """SELECT external_id, author_name, text, url, published_at, parent_external_id
                   FROM comments WHERE article_id=?
                   ORDER BY published_at DESC, id DESC LIMIT ?""",
                (article_id, limit),
            ).fetchall()
        return {
            "items": [dict(row) for row in rows],
            "count": article["comment_count"],
            "updated_at": article["comments_updated_at"],
            "status": article["comments_status"],
        }

    def get_articles(self, ids: list[int]) -> list[dict]:
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        with self.connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM articles WHERE id IN ({placeholders}) ORDER BY published_at DESC", ids
            ).fetchall()
        return [self._article(row) for row in rows]

    def filtered_for_digest(self, preferences: dict, limit: int = 12) -> list[dict]:
        if not preferences:
            return self.recent_for_digest(limit)
        clauses = ["1=1"]
        params: list = []
        period = preferences.get("period", "week")
        days = {"day": 1, "week": 7, "month": 30}.get(period)
        if days:
            clauses.append("published_at >= ?")
            params.append((datetime.now(timezone.utc) - timedelta(days=days)).isoformat())
        scope = preferences.get("scope", "all")
        if scope in {"russia", "international"}:
            clauses.append("scope = ?")
            params.append(scope)
        raw_content_types = preferences.get("content_types")
        if isinstance(raw_content_types, list):
            content_types = [
                item for item in dict.fromkeys(raw_content_types)
                if item in {"industry", "ux", "hobby"}
            ]
        else:
            legacy_type = preferences.get("content_type", "all")
            content_types = [legacy_type] if legacy_type in {"industry", "ux", "hobby"} else []
        if content_types:
            regular_types = [item for item in content_types if item != "hobby"]
            type_clauses = []
            if regular_types:
                type_clauses.append(f"content_type IN ({','.join('?' for _ in regular_types)})")
                params.extend(regular_types)
            if "hobby" in content_types:
                type_clauses.append("EXISTS (SELECT 1 FROM json_each(articles.tags_json) WHERE json_each.value = 'ретро_и_хобби')")
            clauses.append("(" + " OR ".join(type_clauses) + ")")
        tags = list(dict.fromkeys(preferences.get("tags") or []))
        if tags:
            tag_clauses = []
            for tag in tags:
                tag_clauses.append("EXISTS (SELECT 1 FROM json_each(articles.tags_json) WHERE json_each.value = ?)")
                params.append(tag)
            clauses.append("(" + " OR ".join(tag_clauses) + ")")
        params.append(max(1, min(20, int(limit))))
        with self.connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM articles WHERE {' AND '.join(clauses)} ORDER BY published_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._article(row) for row in rows]

    def recent_for_digest(self, limit: int = 12) -> list[dict]:
        limit = max(4, min(20, limit))
        russian_limit = max(1, round(limit * 0.65))
        international_limit = max(1, limit - russian_limit)
        with self.connect() as connection:
            russian = connection.execute(
                "SELECT * FROM articles WHERE scope='russia' ORDER BY published_at DESC, id DESC LIMIT ?",
                (russian_limit,),
            ).fetchall()
            international = connection.execute(
                """SELECT * FROM articles WHERE scope='international'
                   ORDER BY published_at DESC, id DESC LIMIT ?""",
                (international_limit,),
            ).fetchall()
            selected = list(russian) + list(international)
            missing = limit - len(selected)
            if missing > 0:
                excluded = [row["id"] for row in selected]
                clause = f"AND id NOT IN ({','.join('?' for _ in excluded)})" if excluded else ""
                extra = connection.execute(
                    f"SELECT * FROM articles WHERE 1=1 {clause} ORDER BY published_at DESC, id DESC LIMIT ?",
                    (*excluded, missing),
                ).fetchall()
                selected.extend(extra)
        selected.sort(key=lambda row: (row["published_at"], row["id"]), reverse=True)
        return [self._article(row) for row in selected]

    def reclassify_existing(self) -> dict[str, int]:
        updated = 0
        removed = 0
        translation_requeued = 0
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT id, title, title_key, url, summary, summary_ru, content_text, content_text_ru, content_type, tags_json FROM articles ORDER BY id"
            ).fetchall()
            existing_keys = {row["title_key"] for row in rows}
            for row in rows:
                if stored_service_page(row["title"], row["url"]):
                    connection.execute("DELETE FROM articles WHERE id=?", (row["id"],))
                    existing_keys.discard(row["title_key"])
                    removed += 1
                    continue
                title = clean_stored_title(row["title"]) or row["title"]
                key = title_key(title)
                if key != row["title_key"] and key in existing_keys:
                    connection.execute("DELETE FROM articles WHERE id=?", (row["id"],))
                    existing_keys.discard(row["title_key"])
                    removed += 1
                    continue
                summary = display_preview(row["summary"], row["content_text"])
                summary_ru = display_preview(row["summary_ru"], row["content_text_ru"])
                result = classify(title, summary, row["content_text"])
                tags_json = json.dumps(result["tags"], ensure_ascii=False)
                if (
                    row["title"] != title or row["title_key"] != key
                    or row["summary"] != summary or row["summary_ru"] != summary_ru
                    or row["content_type"] != result["content_type"] or row["tags_json"] != tags_json
                ):
                    connection.execute(
                        "UPDATE articles SET title=?, title_key=?, summary=?, summary_ru=?, content_type=?, tags_json=?, updated_at=? WHERE id=?",
                        (title, key, summary, summary_ru, result["content_type"], tags_json, utc_now(), row["id"]),
                    )
                    existing_keys.discard(row["title_key"])
                    existing_keys.add(key)
                    updated += 1
            revision = connection.execute(
                "SELECT value FROM settings WHERE key='translation_refresh_version'"
            ).fetchone()
            if not revision or revision["value"] != TRANSLATION_REFRESH_VERSION:
                translated = connection.execute(
                    "SELECT id, title, summary FROM articles WHERE scope='international' AND language<>'ru' AND translation_status='translated'"
                ).fetchall()
                for row in translated:
                    if not TRANSLATION_REFRESH_TERMS.search(f"{row['title']}\n{row['summary']}"):
                        continue
                    connection.execute(
                        """UPDATE articles SET title_ru='', summary_ru='', content_text_ru='',
                           translation_status='pending', translation_error='', updated_at=? WHERE id=?""",
                        (utc_now(), row["id"]),
                    )
                    translation_requeued += 1
                connection.execute(
                    "INSERT INTO settings(key, value) VALUES ('translation_refresh_version', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (TRANSLATION_REFRESH_VERSION,),
                )
            parser_revision = connection.execute(
                "SELECT value FROM settings WHERE key='parser_refresh_version'"
            ).fetchone()
            if not parser_revision or parser_revision["value"] != PARSER_REFRESH_VERSION:
                connection.execute("DELETE FROM settings WHERE key='source_catalog_fingerprint'")
                connection.execute(
                    "INSERT INTO settings(key, value) VALUES ('parser_refresh_version', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (PARSER_REFRESH_VERSION,),
                )
            connection.commit()
        return {"removed": removed, "updated": updated, "translation_requeued": translation_requeued}

    def pending_translations(self, limit: int = 20) -> list[dict]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT * FROM articles
                   WHERE scope='international' AND language<>'ru' AND translation_status IN ('pending', 'failed')
                   ORDER BY CASE translation_status WHEN 'pending' THEN 0 ELSE 1 END, updated_at, id
                   LIMIT ?""",
                (max(1, min(100, limit)),),
            ).fetchall()
        return [self._article(row) for row in rows]

    def save_translation(self, article_id: int, title_ru: str, summary_ru: str, content_text_ru: str) -> None:
        with self.connect() as connection:
            connection.execute(
                """UPDATE articles SET title_ru=?, summary_ru=?, content_text_ru=?,
                   translation_status='translated', translation_error='', updated_at=? WHERE id=?""",
                (title_ru.strip(), display_preview(summary_ru, content_text_ru), content_text_ru.strip(), utc_now(), article_id),
            )

    def fail_translation(self, article_id: int, error: str) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE articles SET translation_status='failed', translation_error=?, updated_at=? WHERE id=?",
                (error[:1000], utc_now(), article_id),
            )

    def stats(self) -> dict:
        with self.connect() as connection:
            total = connection.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
            today = connection.execute("SELECT COUNT(*) FROM articles WHERE date(published_at)=date('now')").fetchone()[0]
            scopes = connection.execute("SELECT scope, COUNT(*) AS count FROM articles GROUP BY scope").fetchall()
            translations = connection.execute("SELECT translation_status, COUNT(*) AS count FROM articles GROUP BY translation_status").fetchall()
            translation_issues = connection.execute(
                """SELECT id, source, translation_error FROM articles
                   WHERE translation_status='failed' AND translation_error<>''
                   ORDER BY updated_at DESC, id DESC LIMIT 3"""
            ).fetchall()
            sources = connection.execute("SELECT source, scope, COUNT(*) AS count FROM articles GROUP BY source, scope ORDER BY count DESC").fetchall()
            stored_comments = connection.execute("SELECT COUNT(*) FROM comments").fetchone()[0]
            articles_with_comments = connection.execute("SELECT COUNT(*) FROM articles WHERE comment_count>0").fetchone()[0]
            comments_updated_at = connection.execute("SELECT MAX(comments_updated_at) FROM articles").fetchone()[0]
            last = connection.execute("SELECT * FROM fetch_runs ORDER BY id DESC LIMIT 1").fetchone()
        scope_counts = {row["scope"]: row["count"] for row in scopes}
        return {
            "articles": total,
            "stored_comments": stored_comments,
            "articles_with_comments": articles_with_comments,
            "comments_updated_at": comments_updated_at,
            "today": today,
            "russia": scope_counts.get("russia", 0),
            "international": scope_counts.get("international", 0),
            "translations": {row["translation_status"]: row["count"] for row in translations},
            "translation_issues": [dict(row) for row in translation_issues],
            "sources": [dict(row) for row in sources],
            "last_run": dict(last) if last else None,
        }

    def start_run(self, mode: str) -> int:
        with self.connect() as connection:
            cursor = connection.execute(
                "INSERT INTO fetch_runs(mode, status, started_at) VALUES (?, 'running', ?)", (mode, utc_now())
            )
            return int(cursor.lastrowid)

    def finish_run(self, run_id: int, status: str, found: int, inserted: int, message: str = "") -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE fetch_runs SET status=?, finished_at=?, found_count=?, inserted_count=?, message=? WHERE id=?",
                (status, utc_now(), found, inserted, message[:4000], run_id),
            )

    def get_setting(self, key: str, default: str = "") -> str:
        with self.connect() as connection:
            row = connection.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
