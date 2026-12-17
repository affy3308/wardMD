import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app import main


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        main.db = main.Database(Path(self.temp.name) / "api.db")
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        self.temp.cleanup()

    def test_api_requires_login(self):
        self.assertEqual(self.client.get("/api/status").status_code, 401)

    def test_wrong_password_has_feedback(self):
        response = self.client.post("/login", data={"password": "wrong"})
        self.assertEqual(response.status_code, 401)
        self.assertIn("Неверный пароль", response.text)

    def test_login_and_article_filters(self):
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
        self.client.post("/login", data={"password": main.config.APP_PASSWORD})
        russian = self.client.get("/api/articles?scope=russia")
        international = self.client.get("/api/articles?scope=international")
        self.assertEqual(russian.json()["total"], 1)
        self.assertEqual(international.json()["total"], 1)
        self.assertEqual(international.json()["items"][0]["translation_status"], "pending")
        self.assertEqual(self.client.get("/api/articles?scope=unknown").status_code, 400)


if __name__ == "__main__":
    unittest.main()
