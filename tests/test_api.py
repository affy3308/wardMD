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

    def test_digest_uses_recent_articles_without_read_ids(self):
        main.db.save_articles([{"url": "https://habr.com/ru/post/1/", "title": "Умный дом", "source": "Хабр", "published_at": "2026-05-10T12:00:00+00:00", "summary": "Zigbee", "content_text": "Текст", "content_type": "industry", "tags": []}])
        self.assertEqual(self.client.get("/api/digest").status_code, 404)
        with patch("app.main.summarize_articles", new=AsyncMock(return_value="## Россия\n- Свежая новость")) as summary:
            response = self.client.post("/api/summarize", json={})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["articles"], 1)
        self.assertFalse(response.json()["telegram"]["sent"])
        summary.assert_awaited_once()
        saved = self.client.get("/api/digest")
        self.assertEqual(saved.status_code, 200)
        self.assertIn("Свежая новость", saved.json()["markdown"])
        self.assertEqual(main.db.get_setting("last_digest_format"), main.DIGEST_FORMAT_VERSION)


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


if __name__ == "__main__":
    unittest.main()
