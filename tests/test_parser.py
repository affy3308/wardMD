import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from app.keywords import SOURCES
from app.parser import NewsParser, diagnostic_url, make_article, parse_date
from deploy.diagnose_telegram import inspect_response
from deploy.fetch_fonts import FONT_NAMES, install_fonts


class FakeClient:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    async def get(self, url, **kwargs):
        self.calls.append(url)
        if self.fail:
            raise httpx.ConnectError("blocked")
        return httpx.Response(200, request=httpx.Request("GET", url), content=b"ok")


class ParserTests(unittest.TestCase):
    def test_diagnostic_url_removes_credentials_and_query(self):
        self.assertEqual(
            diagnostic_url("https://user:secret@example.com/feed?token=secret"),
            "https://example.com/feed",
        )

    def test_archive_start_is_enforced(self):
        old = make_article("https://habr.com/ru/post/1/", "Умный дом", "Хабр", "2025-12-31T23:59:00+00:00", "Zigbee")
        self.assertIsNone(old)

    def test_relevant_2026_article_is_created(self):
        item = make_article("https://habr.com/ru/post/2/", "Новый датчик для умного дома", "Хабр", "2026-03-01T10:00:00+00:00", "Matter и Thread")
        self.assertIsNotNone(item)
        self.assertIn("железо_и_датчики", item["tags"])

    def test_foreign_article_has_translation_metadata(self):
        item = make_article(
            "https://example.com/matter-sensor", "New Matter sensor for a smart home", "International",
            "2026-03-01T10:00:00+00:00", "A Thread sensor",
            source_info={"country": "US", "language": "en", "scope": "international"},
        )
        self.assertEqual(item["scope"], "international")
        self.assertEqual(item["translation_status"], "pending")

    def test_human_readable_dates_are_supported(self):
        self.assertTrue(parse_date("17 декабря 2026, 12:30").startswith("2026-12-17"))
        self.assertTrue(parse_date("Dec 17, 2026").startswith("2026-12-17"))
        self.assertTrue(parse_date("6th November, 2026").startswith("2026-11-06"))

    def test_tilda_feed_is_parsed_and_copy_prefix_is_removed(self):
        parser = NewsParser.__new__(NewsParser)
        payload = {"posts": [{
            "title": "Copy of PropTech-платформа для ЖКХ", "url": "https://example.com/proptech",
            "published": "2026-12-11 11:12:05", "descr": "Цифровизация недвижимости", "text": "Текст",
        }]}
        items, old = parser._tilda_feed_items(payload, {"name": "Test", "country": "RU", "language": "ru", "scope": "russia"})
        self.assertFalse(old)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "PropTech-платформа для ЖКХ")

    def test_telegram_posts_are_parsed(self):
        parser = NewsParser.__new__(NewsParser)
        html = """<div class='tgme_widget_message' data-post='developer/101'>
        <div class='tgme_widget_message_text'>Единый стандарт цифровых моделей школ<br>Требования для проектирования и эксплуатации</div>
        <a class='tgme_widget_message_date' href='https://t.me/developer/101'><time datetime='2026-12-17T10:00:00+00:00'></time></a></div>"""
        items, old = parser._telegram_items(html, {"name": "Девелопер — Telegram", "country": "RU", "language": "ru", "scope": "russia"})
        self.assertFalse(old)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["url"], "https://t.me/developer/101")
        self.assertEqual(items[0]["title"], "Единый стандарт цифровых моделей школ")
        self.assertIn("Требования", items[0]["content_text"])

    def test_telegram_diagnostics_count_valid_posts(self):
        parser = NewsParser.__new__(NewsParser)
        html = """<html><head><title>Девелопер — Telegram</title></head><body>
        <div class='tgme_widget_message' data-post='developer/101'>
        <div class='tgme_widget_message_text'>Цифровая модель здания</div>
        <a class='tgme_widget_message_date'><time datetime='2026-12-17T10:00:00+00:00'></time></a></div>
        </body></html>""".encode("utf-8")
        response = httpx.Response(200, request=httpx.Request("GET", "https://t.me/s/developer"), content=html)
        result = inspect_response(parser, response, {"name": "Девелопер — Telegram"})
        self.assertEqual(result["status"], 200)
        self.assertEqual(result["post_nodes"], 1)
        self.assertEqual(result["valid_posts"], 1)

    def test_html_cards_are_parsed(self):
        parser = NewsParser.__new__(NewsParser)
        html = """<article><h2><a href='/news/matter-sensor'>Новый Matter датчик для умного дома</a></h2>
        <time datetime='2026-11-01T10:00:00+03:00'></time><p>Zigbee и Thread</p></article>"""
        items, old = parser._html_items(html, {"name": "Test", "url": "https://example.com/news/", "country": "RU", "language": "ru", "scope": "russia"})
        self.assertFalse(old)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["url"], "https://example.com/news/matter-sensor")

    def test_official_proptech_company_sites_are_polled(self):
        expected = {
            "Домиленд": "https://domyland.ru/news",
            "Ujin": "https://ujin.tech/feed/",
            "Profitbase": "https://blog.profitbase.ru/rss/",
            "Диспетчер 24 / OICO": "https://ds24.ru/news/update/",
            "Becar": "https://becar.pro/news/",
        }
        catalog = {item["name"]: item for item in SOURCES}
        for name, url in expected.items():
            self.assertEqual(catalog[name]["url"], url)
            self.assertEqual(catalog[name]["scope"], "russia")

    def test_smart_home_operators_and_regional_players_are_polled(self):
        expected = {
            "Ростелеком — Telegram": "https://t.me/s/rostelecomofficial",
            "Дом.ру — Telegram": "https://t.me/s/domru_official",
            "Уфанет — Telegram": "https://t.me/s/ufanet_official",
            "РосДомофон — блог": "https://rosdomofon.com/blogs",
            "РосДомофон — Telegram": "https://t.me/s/rosdomofon",
            "RamNet — новости": "https://ramnet.ru/o-kompanii/novosti/",
            "Телевокс — новости": "https://televox.online/novosti/",
            "Орион телеком — Telegram": "https://t.me/s/oriontelecom",
            "HiTE PRO — Telegram": "https://t.me/s/hitepro",
        }
        catalog = {item["name"]: item for item in SOURCES}
        for name, url in expected.items():
            self.assertEqual(catalog[name]["url"], url)
            self.assertEqual(catalog[name]["scope"], "russia")
        self.assertEqual(len(catalog), len(SOURCES))


class TelegramFallbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.parser = NewsParser.__new__(NewsParser)
        self.parser.telegram_diagnostics = []
        self.source = {
            "name": "Девелопер — Telegram", "url": "https://t.me/s/developer",
            "country": "RU", "language": "ru", "scope": "russia", "kind": "telegram",
        }
        self.atom = b"""<?xml version='1.0' encoding='UTF-8'?>
        <feed xmlns='http://www.w3.org/2005/Atom'><title>Developer Telegram</title><entry>
        <title>Digital building platform</title><link href='https://t.me/developer/101'/>
        <id>https://t.me/developer/101</id><updated>2026-12-17T10:00:00+00:00</updated>
        <content type='html'>PropTech for building operations</content></entry></feed>"""

    async def test_direct_telegram_success_does_not_use_fallback(self):
        html = b"""<div class='tgme_widget_message' data-post='developer/101'>
        <div class='tgme_widget_message_text'>Digital building platform</div>
        <a class='tgme_widget_message_date'><time datetime='2026-12-17T10:00:00+00:00'></time></a></div>"""
        self.parser.get = AsyncMock(return_value=httpx.Response(
            200, request=httpx.Request("GET", self.source["url"]), content=html,
        ))
        items = await self.parser._collect_telegram(self.source)
        self.assertEqual(len(items), 1)
        self.parser.get.assert_awaited_once()
        self.assertEqual(self.parser.telegram_diagnostics[0]["via"], "direct")

    async def test_failed_direct_request_uses_rss_bridge(self):
        self.parser.get = AsyncMock(side_effect=[
            httpx.ConnectError("blocked"),
            httpx.Response(
                200, request=httpx.Request("GET", "https://rss-bridge.org/bridge01/"),
                content=self.atom,
            ),
        ])
        items = await self.parser._collect_telegram(self.source)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["url"], "https://t.me/developer/101")
        fallback_call = self.parser.get.await_args_list[1]
        self.assertEqual(fallback_call.kwargs["params"]["username"], "developer")
        diagnostic = self.parser.telegram_diagnostics[0]
        self.assertEqual(diagnostic["status"], "ok")
        self.assertEqual(diagnostic["via"], "rss-bridge")
        self.assertEqual(diagnostic["valid_posts"], 1)
        self.assertIn("blocked", diagnostic["direct_error"])

    async def test_failed_direct_and_fallback_requests_are_diagnosed(self):
        self.parser.get = AsyncMock(side_effect=httpx.ConnectError("blocked"))
        items = await self.parser._collect_telegram(self.source)
        self.assertEqual(items, [])
        diagnostic = self.parser.telegram_diagnostics[0]
        self.assertEqual(diagnostic["status"], "error")
        self.assertEqual(diagnostic["via"], "rss-bridge")
        self.assertEqual(diagnostic["valid_posts"], 0)


class HabrSearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_keyword_search_uses_rss_and_does_not_require_hubs(self):
        parser = NewsParser.__new__(NewsParser)
        rss = """<?xml version='1.0' encoding='UTF-8'?>
        <rss version='2.0'><channel><title>Habr search</title><item>
        <title>Домиленд+: как Яндекс превратил удобное приложение для ЖКХ в рекламный баннер</title>
        <link>https://habr.com/ru/articles/1119348/</link>
        <pubDate>Wed, 16 Dec 2026 08:58:30 GMT</pubDate>
        <description>Заявки жителей, пропуска, домофон и оплата ЖКХ.</description>
        </item></channel></rss>""".encode("utf-8")
        parser.get = AsyncMock(return_value=httpx.Response(
            200, request=httpx.Request("GET", "https://habr.com/ru/rss/search/"), content=rss,
        ))
        items = await parser._habr_search("Домиленд", 1)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["url"], "https://habr.com/ru/articles/1119348/")
        self.assertIn("приложения_ЖКХ", items[0]["tags"])
        params = parser.get.await_args.kwargs["params"]
        self.assertEqual(params["q"], "Домиленд")
        self.assertEqual(params["order_by"], "date")


class ProxyFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_direct_failure_retries_through_proxy(self):
        parser = NewsParser.__new__(NewsParser)
        direct = FakeClient(fail=True)
        proxy = FakeClient()
        parser.clients = [("direct", direct), ("proxy-1", proxy)]
        with patch("app.parser.config.PARSER_DELAY_SECONDS", 0), patch("app.parser.random.uniform", return_value=0):
            response = await parser.get("https://example.com/feed")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(direct.calls, ["https://example.com/feed"])
        self.assertEqual(proxy.calls, ["https://example.com/feed"])

    async def test_proxy_is_not_used_after_direct_success(self):
        parser = NewsParser.__new__(NewsParser)
        direct = FakeClient()
        proxy = FakeClient()
        parser.clients = [("direct", direct), ("proxy-1", proxy)]
        with patch("app.parser.config.PARSER_DELAY_SECONDS", 0), patch("app.parser.random.uniform", return_value=0):
            await parser.get("https://example.com/feed")
        self.assertEqual(len(direct.calls), 1)
        self.assertEqual(proxy.calls, [])


class FontInstallerTests(unittest.TestCase):
    def test_existing_local_fonts_do_not_require_network(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            (directory / "fonts.css").write_text("local", encoding="utf-8")
            for name in FONT_NAMES:
                (directory / name).write_bytes(b"font")
            with patch("deploy.fetch_fonts.download", side_effect=AssertionError("network used")):
                install_fonts(directory)
            self.assertEqual((directory / "fonts.css").read_text(encoding="utf-8"), "local")

    def test_changed_remote_css_has_clear_error(self):
        with tempfile.TemporaryDirectory() as temp:
            css = b"/* latin */ @font-face { font-family: 'IBM Plex Sans'; src: local('IBM Plex Sans'); }"
            with patch("deploy.fetch_fonts.download", return_value=css):
                with self.assertRaisesRegex(RuntimeError, "complete Cyrillic/Latin"):
                    install_fonts(Path(temp))


if __name__ == "__main__":
    unittest.main()
