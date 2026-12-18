import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import feedparser
import httpx

from app.keywords import SOURCES
from app.parser import NewsParser, clean_article_title, diagnostic_url, make_article, parse_date, public_image_url, smart_truncate, structured_html_text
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

    def test_html_cards_remove_navigation_duplicates_dates_and_service_pages(self):
        parser = NewsParser.__new__(NewsParser)
        html = """<header><a href='/news/header-story'>Служебная ссылка в шапке сайта</a></header>
        <nav><a href='/dopolnitelnye-uslugi/'>Дополнительные услуги для всех клиентов</a></nav>
        <main><section class='news-list'>
        <article><h2><a href='/news/bms'>Новая BMS для жилого комплекса 01.01.2027!.</a></h2>
        <time datetime='2026-12-01T10:00:00+03:00'></time><p>Первый абзац о диспетчеризации.</p><ul><li>KNX</li><li>Modbus</li></ul></article>
        <article><h2><a href='/news/bms'>Новая BMS для жилого комплекса 01.01.2027!.</a></h2>
        <time datetime='2026-12-01T10:00:00+03:00'></time><p>Дубликат карточки.</p></article>
        <article><h2><a href='/news/intercom'>Обновление домофонов в многоквартирном доме</a></h2>
        <time datetime='2026-12-02T10:00:00+03:00'></time><p>Отдельная новость про СКУД.</p></article>
        </section></main><footer><a href='/privacy/'>Политика конфиденциальности компании</a><a href='tel:+7999'>+7 999</a></footer>"""
        items, old = parser._html_items(html, {"name": "Телевокс", "url": "https://televox.online/novosti/", "country": "RU", "language": "ru", "scope": "russia"})
        valid = [item for item in items if item]
        self.assertFalse(old)
        self.assertEqual(len(valid), 2)
        self.assertEqual(valid[0]["title"], "Новая BMS для жилого комплекса")
        self.assertNotIn("01.01.2027", valid[0]["summary"])
        self.assertNotIn("Новая BMS", valid[0]["summary"])
        self.assertIn("\n", valid[0]["summary"])
        self.assertIn("- KNX", valid[0]["summary"])
        self.assertNotIn("Обновление домофонов", valid[0]["summary"])
        self.assertFalse(any("Политика" in item["title"] for item in valid))

    def test_structured_text_and_truncation_preserve_readable_boundaries(self):
        text = structured_html_text("<h2>Заголовок</h2><p>Первый абзац.</p><p>Второй абзац.</p><ul><li>KNX</li><li>Modbus</li></ul>")
        self.assertIn("Заголовок\n", text)
        self.assertIn("Первый абзац.\n", text)
        self.assertIn("- KNX", text)
        self.assertEqual(smart_truncate("alpha beta gamma delta", 14), "alpha beta…")
        self.assertEqual(clean_article_title("Событие 01.01.2027!."), "Событие")

    def test_plain_schedule_is_reduced_to_short_preview(self):
        content = """График работы на новогодние праздники:
        Абонентский отдел:
        Офис Амурская, д. 230
        с 31.12.2026 по 10.01.2027 - выходной
        Офис Кантемирова, д. 23
        31.12.2026 - с 09:00 до 16:00
        01 и 02 января - выходной
        03 января - с 09:00 до 18:00
        с 04 января по 06 января - с 09:00 до 21:00
        07 января - с 09:00 до 18:00
        Call-центр:
        31.12.2026 - с 08:00 до 17:00"""
        item = make_article(
            "https://televox.online/novosti/schedule.html", "График работы на праздники", "Телевокс",
            "2026-12-31T00:00:00+00:00", content, content,
        )
        self.assertEqual(
            item["summary"],
            "График работы на новогодние праздники.\n\nПолное расписание — в оригинале материала.",
        )
        self.assertNotIn("09:00", item["summary"])
        self.assertNotIn("Офис Амурская", item["summary"])
        self.assertIn("03 января", item["content_text"])

    def test_plain_tariff_dump_keeps_explanatory_prose(self):
        content = """Уважаемые абоненты! С 12 января изменится абонентская плата из-за роста затрат на инфраструктуру.
        Тариф
        Новая абонентская плата с 12.01.2027
        Эталон
        990
        Идеальный
        1 320
        ТелевоксТВ
        750
        Умный двор
        770
        Благодарим за понимание."""
        item = make_article(
            "https://televox.online/novosti/tariffs.html", "Индексация тарифных планов", "Телевокс",
            "2026-12-11T00:00:00+00:00", content, content,
        )
        self.assertIn("роста затрат на инфраструктуру", item["summary"])
        self.assertIn("Благодарим за понимание", item["summary"])
        self.assertNotIn("Эталон", item["summary"])
        self.assertNotIn("1 320", item["summary"])

    def test_televox_empty_previews_keep_effective_dates_and_clean_publication_dates(self):
        parser = NewsParser.__new__(NewsParser)
        html = """<div class='row'><div class='col-sm-12'><a class='news-link' href='/novosti/tariffs.html'>
        <div class='h3 news-title'>Индексация тарифных планов с 12.01.2027г.</div>
        <div class='text-dark'></div><div class='text-muted'>11 декабря 2026</div></a></div>
        <div class='col-sm-12'><a class='news-link' href='/novosti/promo.html'>
        <div class='h3 news-title'>Новогодняя акция для абонентов</div>
        <div class='text-dark'>Содержательный анонс акции.</div><div class='text-muted'>3 декабря 2026</div></a></div></div>"""
        source = {"name": "Телевокс — новости", "url": "https://televox.online/novosti/", "country": "RU", "language": "ru", "scope": "russia"}
        items, _ = parser._html_items(html, source)
        self.assertEqual(items[0]["title"], "Индексация тарифных планов с 12.01.2027г.")
        self.assertEqual(items[0]["summary"], "")
        self.assertEqual(items[1]["title"], "Новогодняя акция для абонентов")
        self.assertEqual(items[1]["summary"], "Содержательный анонс акции.")
        self.assertEqual(clean_article_title("График работы с 31.12.2026г. по 10.01.2027г."), "График работы с 31.12.2026г. по 10.01.2027г.")
        self.assertEqual(public_image_url("", "https://televox.online/novosti/tariffs.html"), "")
        article = "<div class='news-content'><p>Уважаемые абоненты! Публикуем новые тарифы и полные условия изменения стоимости услуг.</p></div>"
        content, image = NewsParser._article_details(article, "https://televox.online/novosti/tariffs.html")
        self.assertIn("Публикуем новые тарифы", content)
        self.assertEqual(image, "")

    def test_article_details_remove_table_dumps_and_keep_meaningful_prose(self):
        html = """<div class='news-content'>
        <p>Уважаемые абоненты! С 12 января изменится абонентская плата из-за роста затрат на инфраструктуру.</p>
        <p>Благодарим за понимание.</p>
        <blockquote><div><table><tr><th>Тариф</th><th>Новая абонентская плата с 12.01.2027</th></tr>
        <tr><td>Эталон</td><td>990</td></tr><tr><td>Идеальный</td><td>1 320</td></tr>
        <tr><td>Умный двор</td><td>770</td></tr></table></div></blockquote>
        <p>Юридические лица могут уточнить стоимость услуг в рамках своего договора.</p></div>"""
        content, _ = NewsParser._article_details(html, "https://televox.online/novosti/tariffs.html")
        self.assertIn("С 12 января изменится абонентская плата", content)
        self.assertIn("Благодарим за понимание", content)
        self.assertIn("уточнить стоимость услуг", content)
        self.assertNotIn("Эталон", content)
        self.assertNotIn("1 320", content)
        self.assertNotIn("Новая абонентская плата", content)

    def test_article_details_extract_og_image_and_clean_structured_body(self):
        html = """<html><head><meta property='og:image' content='/images/bms.jpg'></head><body>
        <header>Телефон и личный кабинет</header><main><article><div class='article-content'>
        <h2>Практический выпуск</h2><p>Первый абзац о системе.</p><ul><li>Проверить шлюз</li></ul>
        </div></article></main><footer>Оплатить</footer></body></html>"""
        content, image = NewsParser._article_details(html, "https://example.com/news/bms")
        self.assertEqual(image, "https://example.com/images/bms.jpg")
        self.assertIn("Первый абзац о системе.\n", content)
        self.assertIn("- Проверить шлюз", content)
        self.assertNotIn("личный кабинет", content)
        self.assertNotIn("Оплатить", content)

    def test_ramnet_typography_body_is_enriched_and_compacted(self):
        html = """<main class='page-content'><div class='white-box'><div class='typography'>
        <p>График работы с 12 по 14 июня.</p>
        <p>Поздравляем всех с наступающим праздником — Днём России!</p>
        <p>Абонентский отдел: с 09:00 до 21:00</p>
        <p>+7(496)465-99-99</p>
        <p>Техническая поддержка: круглосуточно, технический перерыв с 03:00 до 05:00.</p>
        <p>Мы всегда на связи, чтобы оперативно решать проблемы и обеспечивать доступ к стабильному интернету.</p>
        </div></div></main>"""
        content, _ = NewsParser._article_details(html, "https://ramnet.ru/o-kompanii/novosti/novosti-kompanii/grafik12_14June/")
        item = make_article(
            "https://ramnet.ru/o-kompanii/novosti/novosti-kompanii/grafik12_14June/",
            "График работы с 12 по 14 июня.", "RamNet — новости", "2026-06-10T00:00:00+00:00", "Подробнее", content,
        )
        self.assertIn("Поздравляем всех", item["summary"])
        self.assertIn("Мы всегда на связи", item["summary"])
        self.assertNotIn("465-99-99", item["summary"])
        self.assertNotIn("09:00", item["summary"])

    def test_rss_image_and_content_structure_are_preserved(self):
        parser = NewsParser.__new__(NewsParser)
        parsed = feedparser.parse("""<rss version='2.0' xmlns:media='http://search.yahoo.com/mrss/'><channel><item>
        <title>Новая BMS для здания</title><link>https://example.com/news/bms</link>
        <pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate><media:thumbnail url='https://example.com/bms.jpg'/>
        <description><![CDATA[<p>Первый абзац.</p><ul><li>Modbus</li></ul>]]></description>
        </item></channel></rss>""")
        items, _ = parser._feed_items(parsed, {"name": "Test", "country": "RU", "language": "ru", "scope": "russia"})
        self.assertEqual(items[0]["image_url"], "https://example.com/bms.jpg")
        self.assertIn("Первый абзац.\n", items[0]["summary"])
        self.assertIn("- Modbus", items[0]["summary"])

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


class HtmlEnrichmentTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_listing_summary_is_replaced_by_article_content(self):
        parser = NewsParser.__new__(NewsParser)
        source = {"name": "Телевокс — новости", "url": "https://televox.online/novosti/", "country": "RU", "language": "ru", "scope": "russia"}
        listing = """<div><a class='news-link' href='/novosti/tariffs.html'>
        <div class='news-title'>Индексация тарифных планов с 12.01.2027г.</div>
        <div class='text-dark'></div><div class='text-muted'>11 декабря 2026</div></a></div>"""
        items, _ = parser._html_items(listing, source)
        parser.get = AsyncMock(return_value=httpx.Response(
            200,
            request=httpx.Request("GET", items[0]["url"]),
            text="<div class='news-content'><p>Уважаемые абоненты! С 12 января изменяется стоимость тарифных планов. Полные условия приведены в таблице.</p></div>",
        ))
        await parser._enrich_html_items(items, source)
        self.assertIn("С 12 января изменяется стоимость", items[0]["summary"])
        self.assertNotIn("11 декабря 2026", items[0]["summary"])
        self.assertTrue(items[0]["replace_content"])

    async def test_generic_preview_is_enriched_before_regular_listing_summary(self):
        parser = NewsParser.__new__(NewsParser)
        source = {"name": "RamNet — новости", "url": "https://ramnet.ru/o-kompanii/novosti/", "country": "RU", "language": "ru", "scope": "russia"}
        regular = make_article(
            "https://ramnet.ru/o-kompanii/novosti/regular/", "Обычная новость компании", source["name"],
            "2026-12-10T00:00:00+00:00", "Содержательный анонс из списка новостей.",
        )
        generic = make_article(
            "https://ramnet.ru/o-kompanii/novosti/generic/", "Новость с пустым анонсом", source["name"],
            "2026-12-11T00:00:00+00:00", "Подробнее",
        )
        parser.get = AsyncMock(return_value=httpx.Response(
            200,
            request=httpx.Request("GET", generic["url"]),
            text="<article><div class='article-content'><p>Полный текст статьи загружен сразу при сборе новостей.</p></div></article>",
        ))
        with patch("app.parser.config.HTML_ARTICLE_ENRICH_LIMIT", 1):
            await parser._enrich_html_items([regular, generic], source)
        parser.get.assert_awaited_once_with(generic["url"])
        self.assertIn("Полный текст статьи", generic["summary"])
        self.assertEqual(regular["summary"], "Содержательный анонс из списка новостей.")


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


class CommentParserTests(unittest.IsolatedAsyncioTestCase):
    async def test_habr_comments_are_cleaned_limited_and_linked(self):
        parser = NewsParser.__new__(NewsParser)
        nodes = []
        for index in range(1, 13):
            level = index - 1
            nodes.append(f"""<div class='tm-comment-thread__indent_l-{level}' data-comment-body='{index}'>
            <a class='tm-user-info__username'>user{index}</a>
            <a class='tm-comment-thread__comment-link' href='#comment_{index}'><time datetime='2026-12-{index:02d}T10:00:00Z'></time></a>
            <div class='tm-comment__body-content'><p>Комментарий {index}</p><script>privateData()</script></div></div>""")
        html = f"<span class='tm-comments-wrapper__comments-count'>12</span>{''.join(nodes)}"
        comments, total = parser._habr_comments(html, "https://habr.com/ru/articles/1119348/")
        self.assertEqual(total, 12)
        self.assertEqual(len(comments), 10)
        self.assertEqual(comments[0]["external_id"], "12")
        self.assertEqual(comments[0]["parent_external_id"], "11")
        self.assertEqual(comments[0]["url"], "https://habr.com/ru/articles/1119348/#comment_12")
        self.assertNotIn("privateData", comments[0]["text"])
        self.assertTrue(all("email" not in item and "ip" not in item for item in comments))

    async def test_legacy_habr_comment_markup_is_supported(self):
        parser = NewsParser.__new__(NewsParser)
        html = """<div class='comment_item' id='comment_99'>
        <a class='comment-item__username'>legacy</a><time datetime='2026-12-01T10:00:00Z'></time>
        <div class='message html_format'>Старая разметка</div></div>"""
        comments, total = parser._habr_comments(html, "https://habr.com/ru/post/123/")
        self.assertEqual(total, 1)
        self.assertEqual(comments[0]["external_id"], "99")
        self.assertEqual(comments[0]["author_name"], "legacy")
        self.assertEqual(comments[0]["text"], "Старая разметка")

    async def test_habr_collection_uses_public_comments_page(self):
        parser = NewsParser.__new__(NewsParser)
        response = httpx.Response(
            200, request=httpx.Request("GET", "https://habr.com/ru/articles/1119348/comments/"),
            text="<span class='tm-comments-wrapper__comments-count'>0</span>",
        )
        parser.get = AsyncMock(return_value=response)
        result = await parser.collect_comments({"url": "https://habr.com/ru/articles/1119348/"})
        self.assertEqual(result["status"], "ok")
        parser.get.assert_awaited_once_with("https://habr.com/ru/articles/1119348/comments/")

    async def test_wordpress_discovery_and_public_fields(self):
        parser = NewsParser.__new__(NewsParser)
        article_html = """<html><head>
        <link rel='https://api.w.org/' href='https://example.com/wp-json/'>
        <link rel='shortlink' href='https://example.com/?p=42'></head>
        <body class='postid-42'></body></html>"""
        article_response = httpx.Response(
            200, request=httpx.Request("GET", "https://example.com/news/matter"), text=article_html,
        )
        comments_response = httpx.Response(
            200, request=httpx.Request("GET", "https://example.com/wp-json/wp/v2/comments"),
            headers={"X-WP-Total": "11"},
            json=[{
                "id": 7, "author_name": "Reader", "author_email": "private@example.com",
                "author_ip": "192.0.2.1", "content": {"rendered": "<p>Useful&nbsp;comment</p><script>hidden()</script>"},
                "date_gmt": "2026-12-17T10:00:00", "link": "https://example.com/news/matter#comment-7", "parent": 0,
            }],
        )
        parser.get = AsyncMock(side_effect=[article_response, comments_response])
        result = await parser.collect_comments({"url": "https://example.com/news/matter"})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["total"], 11)
        self.assertEqual(len(result["comments"]), 1)
        comment = result["comments"][0]
        self.assertEqual(comment["text"], "Useful comment")
        self.assertNotIn("author_email", comment)
        self.assertNotIn("author_ip", comment)
        self.assertNotIn("hidden", comment["text"])
        request = parser.get.await_args_list[1]
        self.assertEqual(request.args[0], "https://example.com/wp-json/wp/v2/comments")
        self.assertEqual(request.kwargs["params"]["post"], "42")
        self.assertEqual(request.kwargs["params"]["per_page"], 10)
        self.assertNotIn("author_email", request.kwargs["params"]["_fields"])
        self.assertNotIn("author_ip", request.kwargs["params"]["_fields"])

    async def test_wordpress_api_cannot_redirect_collection_to_another_host(self):
        parser = NewsParser.__new__(NewsParser)
        response = httpx.Response(
            200, request=httpx.Request("GET", "https://example.com/news/matter"),
            text="<link rel='https://api.w.org/' href='http://169.254.169.254/wp-json/'><body class='postid-42'>",
        )
        parser.get = AsyncMock(return_value=response)
        result = await parser.collect_comments({"url": "https://example.com/news/matter"})
        self.assertEqual(result["status"], "unsupported")
        self.assertEqual(parser.get.await_count, 1)

    async def test_disabled_wordpress_comments_do_not_fail_collection(self):
        parser = NewsParser.__new__(NewsParser)
        article_response = httpx.Response(
            200, request=httpx.Request("GET", "https://example.com/news/matter"),
            text="<link rel='https://api.w.org/' href='https://example.com/wp-json/'><body class='postid-42'>",
        )
        request = httpx.Request("GET", "https://example.com/wp-json/wp/v2/comments")
        denied = httpx.HTTPStatusError("denied", request=request, response=httpx.Response(403, request=request))
        parser.get = AsyncMock(side_effect=[article_response, denied])
        result = await parser.collect_comments({"url": "https://example.com/news/matter"})
        self.assertEqual(result, {"status": "unsupported", "comments": [], "total": 0})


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
