import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app import main


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.previous_public_access = main.config.PUBLIC_ACCESS
        main.config.PUBLIC_ACCESS = True
        main.action_attempts.clear()
        main.db = main.Database(Path(self.temp.name) / "api.db")
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        main.config.PUBLIC_ACCESS = self.previous_public_access
        self.temp.cleanup()

    def test_public_home_and_api_do_not_require_login(self):
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn("WardMD", home.text)
        status = self.client.get("/api/status")
        self.assertEqual(status.status_code, 200)
        self.assertTrue(status.json()["public_access"])
        self.assertGreater(status.json()["process"]["rss_mb"], 0)
        self.assertGreaterEqual(status.json()["process"]["peak_rss_mb"], status.json()["process"]["rss_mb"])
        login = self.client.get("/login", follow_redirects=False)
        self.assertEqual(login.status_code, 303)
        self.assertEqual(login.headers["location"], "/")

    def test_api_requires_login_in_private_mode(self):
        main.config.PUBLIC_ACCESS = False
        self.assertEqual(self.client.get("/api/status").status_code, 401)
        home = self.client.get("/", follow_redirects=False)
        self.assertEqual(home.status_code, 303)
        self.assertEqual(home.headers["location"], "/login")

    def test_wrong_password_has_feedback(self):
        main.config.PUBLIC_ACCESS = False
        response = self.client.post("/login", data={"password": "wrong"})
        self.assertEqual(response.status_code, 401)
        self.assertIn("Неверный пароль", response.text)

    def test_login_and_article_filters(self):
        main.config.PUBLIC_ACCESS = False
        main.db.save_articles([{"url": "https://habr.com/ru/post/1/", "title": "Умный дом", "source": "Хабр", "published_at": "2026-05-10T12:00:00+00:00", "summary": "Zigbee", "content_text": "Текст", "content_type": "industry", "tags": ["железо_и_датчики"]}])
        response = self.client.post("/login", data={"password": main.config.APP_PASSWORD}, follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertIn("wardmd_session", response.cookies)
        articles = self.client.get("/api/articles?favorite_ids=1")
        self.assertEqual(articles.status_code, 200)
        self.assertEqual(articles.json()["total"], 1)
        status = self.client.get("/api/status")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["articles"], 1)

    def test_international_scope_filter(self):
        main.db.save_articles([
            {"url": "https://habr.com/ru/post/1/", "title": "Умный дом", "source": "Хабр", "published_at": "2026-05-10T12:00:00+00:00", "summary": "Zigbee", "content_text": "Текст", "content_type": "industry", "tags": []},
            {"url": "https://example.com/matter", "title": "Matter for smart homes", "source": "CSA", "published_at": "2026-05-11T12:00:00+00:00", "summary": "Thread", "content_text": "Text", "content_type": "industry", "tags": [], "country": "US", "language": "en", "scope": "international"},
        ])
        russian = self.client.get("/api/articles?scope=russia")
        international = self.client.get("/api/articles?scope=international")
        combined = self.client.get("/api/articles?scope=all")
        self.assertEqual(russian.json()["total"], 1)
        self.assertEqual(international.json()["total"], 1)
        self.assertEqual(combined.json()["total"], 2)
        self.assertEqual(international.json()["items"][0]["translation_status"], "pending")
        self.assertEqual(self.client.get("/api/articles?scope=unknown").status_code, 400)

    def test_article_source_filter_image_and_https_csp(self):
        main.db.save_articles([
            {"url": "https://example.com/1", "title": "Первая новость", "source": "Телевокс", "published_at": "2026-05-10T12:00:00+00:00", "summary": "Анонс", "content_text": "Текст", "content_type": "industry", "tags": [], "image_url": "https://example.com/preview.jpg"},
            {"url": "https://example.com/2", "title": "Вторая новость", "source": "RamNet", "published_at": "2026-05-11T12:00:00+00:00", "summary": "Анонс", "content_text": "Текст", "content_type": "industry", "tags": []},
        ])
        response = self.client.get("/api/articles?source=Телевокс")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], 1)
        self.assertEqual(response.json()["items"][0]["image_url"], "https://example.com/preview.jpg")
        self.assertIn("img-src 'self' data: https:", response.headers["content-security-policy"])

    def test_article_filters_accept_multiple_values(self):
        main.db.save_articles([
            {"url": "https://example.com/1", "title": "Первая новость", "source": "Телевокс", "published_at": "2026-05-10T12:00:00+00:00", "summary": "Анонс", "content_text": "Текст", "content_type": "industry", "tags": ["железо_и_датчики"]},
            {"url": "https://example.com/2", "title": "Вторая новость", "source": "RamNet", "published_at": "2026-05-11T12:00:00+00:00", "summary": "Анонс", "content_text": "Текст", "content_type": "ux", "tags": ["протоколы_и_DIY"]},
            {"url": "https://example.com/3", "title": "Третья новость", "source": "Другой", "published_at": "2026-05-12T12:00:00+00:00", "summary": "Анонс", "content_text": "Текст", "content_type": "industry", "tags": ["разное"]},
        ])
        response = self.client.get(
            "/api/articles?source=Телевокс&source=RamNet"
            "&content_type=industry&content_type=ux"
            "&tag=железо_и_датчики&tag=протоколы_и_DIY"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], 2)
        self.assertEqual({item["source"] for item in response.json()["items"]}, {"Телевокс", "RamNet"})

    def test_article_filters_exclude_sources(self):
        main.db.save_articles([
            {"url": "https://example.com/1", "title": "Первая новость", "source": "Телевокс", "published_at": "2026-05-10T12:00:00+00:00", "summary": "Анонс", "content_text": "Текст", "content_type": "industry", "tags": []},
            {"url": "https://example.com/2", "title": "Вторая новость", "source": "RamNet", "published_at": "2026-05-11T12:00:00+00:00", "summary": "Анонс", "content_text": "Текст", "content_type": "industry", "tags": []},
            {"url": "https://example.com/3", "title": "Третья новость", "source": "Другой", "published_at": "2026-05-12T12:00:00+00:00", "summary": "Анонс", "content_text": "Текст", "content_type": "industry", "tags": []},
        ])
        excluded = self.client.get("/api/articles?exclude_source=Телевокс&exclude_source=RamNet")
        self.assertEqual(excluded.status_code, 200)
        self.assertEqual([item["source"] for item in excluded.json()["items"]], ["Другой"])
        combined = self.client.get("/api/articles?source=Телевокс&source=RamNet&exclude_source=RamNet")
        self.assertEqual([item["source"] for item in combined.json()["items"]], ["Телевокс"])

    def test_cards_render_text_without_external_images(self):
        script = (main.STATIC_DIR / "app.js").read_text(encoding="utf-8")
        self.assertIn("node.append(top, title, originalTitle, summary, tags, actions);", script)
        self.assertNotIn("article.image_url", script)
        self.assertNotIn("article-preview", script)
        self.assertNotIn('createElement("img")', script)
        styles = (main.STATIC_DIR / "styles.css").read_text(encoding="utf-8")
        self.assertNotIn(".article-preview", styles)
        home = self.client.get("/")
        self.assertIn('/static/app.js?v=20261223-source-exclusions', home.text)
        self.assertIn('/static/styles.css?v=20261223-source-exclusions', home.text)

    def test_frontend_supports_multiple_filters(self):
        script = (main.STATIC_DIR / "app.js").read_text(encoding="utf-8")
        self.assertIn('params.append("content_type", value)', script)
        self.assertIn('params.append("source", value)', script)
        self.assertIn('params.append("exclude_source", value)', script)
        self.assertIn('params.append("tag", value)', script)
        self.assertIn('checkbox.type = "checkbox"', script)
        self.assertIn('function toggleSourceExclusion(source)', script)
        self.assertIn('exclude.className = "source-catalog-exclude"', script)
        home = self.client.get("/")
        self.assertIn('id="clear-sources"', home.text)
        self.assertIn('id="apply-sources"', home.text)
        self.assertIn('Тип контента <small>можно несколько</small>', home.text)
        self.assertIn('Категории <small>можно несколько</small>', home.text)

    def test_source_catalog_includes_configured_sources_with_zero_articles(self):
        response = self.client.get("/api/sources")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["total"], len(main.SOURCES))
        self.assertTrue(any(item["kind"] == "telegram" for item in data["items"]))
        self.assertTrue(all("count" in item and "url" in item for item in data["items"]))
        self.assertTrue(any(item["count"] == 0 for item in data["items"]))

    def test_source_catalog_fingerprint_tracks_new_sources(self):
        first_source = {"name": "One", "url": "https://one.example", "country": "RU", "language": "ru", "kind": "rss"}
        second_source = {"name": "Two", "url": "https://two.example", "country": "RU", "language": "ru", "kind": "telegram"}
        with patch("app.main.SOURCES", [first_source]):
            first = main.source_catalog_fingerprint()
        with patch("app.main.SOURCES", [first_source, second_source]):
            second = main.source_catalog_fingerprint()
        self.assertNotEqual(first, second)

    def test_rate_limit_history_is_bounded_and_expires(self):
        now = 1000000.0
        store = {f"refresh:192.0.2.{index}": [now - index * 0.1] for index in range(1100)}
        store["refresh:expired"] = [now - main.ATTEMPTS_TTL_SECONDS - 1]
        main.prune_attempts(store, now)
        self.assertEqual(len(store), main.ATTEMPTS_MAX_KEYS)
        self.assertNotIn("refresh:expired", store)
        self.assertIn("refresh:192.0.2.0", store)

    def test_comments_endpoint_is_public_capped_and_private_mode_is_protected(self):
        main.db.save_articles([{"url": "https://habr.com/ru/post/1/", "title": "Умный дом", "source": "Хабр", "published_at": "2026-05-10T12:00:00+00:00", "summary": "Zigbee", "content_text": "Текст", "content_type": "industry", "tags": []}])
        comments = [{
            "external_id": str(index), "author_name": f"user{index}", "text": f"comment {index}",
            "url": f"https://habr.com/ru/post/1/#comment_{index}", "published_at": f"2026-05-{index:02d}T12:00:00+00:00",
        } for index in range(1, 13)]
        main.db.save_comments(1, comments, total=12)
        metadata = self.client.get("/api/articles")
        self.assertEqual(metadata.json()["items"][0]["comment_count"], 12)
        response = self.client.get("/api/articles/1/comments")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 12)
        self.assertEqual(len(response.json()["items"]), 10)
        self.assertEqual(response.json()["items"][0]["author_name"], "user10")
        self.assertEqual(self.client.get("/api/articles/999/comments").status_code, 404)
        main.config.PUBLIC_ACCESS = False
        self.assertEqual(self.client.get("/api/articles/1/comments").status_code, 401)

    def test_digest_uses_recent_articles_without_read_ids(self):
        main.db.save_articles([{"url": "https://habr.com/ru/post/1/", "title": "Умный дом", "source": "Хабр", "published_at": "2026-05-10T12:00:00+00:00", "summary": "Zigbee", "content_text": "Текст", "content_type": "industry", "tags": []}])
        main.db.save_comments(1, [{"external_id": "1", "author_name": "Reader", "text": "COMMENT_ONLY", "url": "https://habr.com/ru/post/1/#comment_1", "published_at": "2026-05-10T13:00:00+00:00"}], total=1)
        self.assertEqual(self.client.get("/api/digest").status_code, 404)
        with patch("app.main.summarize_articles", new=AsyncMock(return_value="## Россия\n- Свежая новость")) as summary:
            response = self.client.post("/api/summarize", json={})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["articles"], 1)
        self.assertFalse(response.json()["telegram"]["sent"])
        summary.assert_awaited_once()
        self.assertNotIn("comments", summary.await_args.args[0][0])
        self.assertNotIn("COMMENT_ONLY", response.json()["markdown"])
        saved = self.client.get("/api/digest")
        self.assertEqual(saved.status_code, 200)
        self.assertIn("Свежая новость", saved.json()["markdown"])
        self.assertEqual(main.db.get_setting("last_digest_format"), main.DIGEST_FORMAT_VERSION)
    def test_digest_response_matches_five_visible_articles(self):
        articles = []
        for index in range(1, 13):
            international = index > 8
            articles.append({
                "url": f"https://example.com/{index}", "title": f"Материал {index}",
                "source": "Тест", "published_at": "2026-05-10T12:00:00+00:00", "summary": "Анонс",
                "content_text": "Текст", "content_type": "industry", "tags": [],
                "country": "US" if international else "RU", "language": "en" if international else "ru",
                "scope": "international" if international else "russia",
            })
        main.db.save_articles(articles)
        with patch("app.main.summarize_articles", new=AsyncMock(return_value="Дайджест")) as summary:
            response = self.client.post("/api/summarize", json={})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["articles"], 5)
        self.assertEqual(len(response.json()["article_ids"]), 5)
        self.assertEqual(len(summary.await_args.args[0]), 5)
        self.assertEqual(main.db.get_setting("last_digest_articles"), "5")


class AutomaticDigestTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_articles_trigger_digest_and_telegram(self):
        with tempfile.TemporaryDirectory() as temp:
            previous_db = main.db
            main.db = main.Database(Path(temp) / "auto.db")
            try:
                article = {"url": "https://habr.com/ru/post/1/", "title": "Умный дом", "source": "Хабр", "published_at": "2026-05-10T12:00:00+00:00", "summary": "Zigbee", "content_text": "Текст", "content_type": "industry", "tags": []}
                with (
                    patch("app.main.parser.collect", new=AsyncMock(return_value=[article])),
                    patch("app.main.translator.translate_pending", new=AsyncMock(return_value=0)),
                    patch("app.main.summarize_articles", new=AsyncMock(return_value="## Россия\n- Новость")),
                    patch("app.main.telegram.send_automatic_digests", new=AsyncMock(return_value={"chats": 1, "messages": 1, "errors": 0})) as send,
                    patch("app.main.config.MOONSHOT_API_KEY", "test"),
                ):
                    await main.run_parser("update")
                self.assertEqual(main.db.get_setting("last_digest_markdown"), "## Россия\n- Новость")
                send.assert_awaited_once_with()
                self.assertEqual(main.db.stats()["last_run"]["status"], "success")
                self.assertEqual(
                    main.db.get_setting("source_catalog_fingerprint"),
                    main.source_catalog_fingerprint(),
                )
            finally:
                main.db = previous_db


class CommentsJobTests(unittest.IsolatedAsyncioTestCase):
    async def test_comments_job_is_independent_and_continues_after_error(self):
        with tempfile.TemporaryDirectory() as temp:
            previous_db = main.db
            main.db = main.Database(Path(temp) / "comments.db")
            try:
                articles = [
                    {"url": "https://habr.com/ru/post/1/", "title": "Умный дом", "source": "Хабр", "published_at": "2026-05-10T12:00:00+00:00", "summary": "Zigbee", "content_text": "Текст", "content_type": "industry", "tags": []},
                    {"url": "https://habr.com/ru/post/2/", "title": "Домофон", "source": "Хабр", "published_at": "2026-05-11T12:00:00+00:00", "summary": "СКУД", "content_text": "Текст", "content_type": "industry", "tags": []},
                ]
                main.db.save_articles(articles)
                result = {"status": "ok", "total": 1, "comments": [{"external_id": "1", "author_name": "Reader", "text": "Public", "url": "https://habr.com/ru/post/2/#comment_1", "published_at": "2026-05-11T13:00:00+00:00", "parent_external_id": ""}]}
                async def collect_comments(article):
                    if article["url"].endswith("/1/"):
                        raise RuntimeError("temporary")
                    return result
                with patch("app.main.parser.collect_comments", new=AsyncMock(side_effect=collect_comments)) as collect:
                    await main.run_comments()
                self.assertEqual(collect.await_count, 2)
                self.assertEqual(main.db.list_comments(2)["items"][0]["text"], "Public")
                self.assertEqual(main.db.get_setting("last_comments_run_status"), "partial")
                self.assertIsNone(main.db.stats()["last_run"])
            finally:
                main.db = previous_db


if __name__ == "__main__":
    unittest.main()
