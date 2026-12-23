import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.db import Database


def article(article_id=1, title="Умный дом и Zigbee", url="https://habr.com/ru/post/1/"):
    return {"url": url, "title": title, "source": "Хабр", "published_at": "2026-05-10T12:00:00+00:00", "summary": "Опыт настройки", "content_text": "Текст", "content_type": "ux", "tags": ["протоколы_и_DIY"]}


def foreign_article():
    return {
        "url": "https://example.com/matter", "title": "A Matter sensor for smart homes", "source": "International",
        "published_at": "2026-05-11T12:00:00+00:00", "summary": "A Thread sensor", "content_text": "Full text",
        "content_type": "industry", "tags": ["железо_и_датчики"], "country": "US", "language": "en",
        "scope": "international", "translation_status": "pending",
    }


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "test.db")

    def tearDown(self):
        self.temp.cleanup()

    def test_url_and_title_are_deduplicated(self):
        self.db.save_articles([article()])
        found, inserted = self.db.save_articles([article(url="https://habr.com/ru/post/2/")])
        self.assertEqual(inserted, 0)
        self.assertEqual(self.db.stats()["articles"], 1)

    def test_existing_article_title_and_summary_are_refreshed_from_source(self):
        url = "https://televox.online/novosti/tariffs.html"
        broken = article(title="Индексация тарифных планов с", url=url)
        broken["summary"] = "12.01.2027г.\n\n11 декабря 2026"
        self.db.save_articles([broken])
        fixed = article(title="Индексация тарифных планов с 12.01.2027г.", url=url)
        fixed["summary"] = "Уважаемые абоненты! Публикуем новые тарифы и условия."
        fixed["content_text"] = fixed["summary"]
        found, inserted = self.db.save_articles([fixed])
        self.assertEqual((found, inserted), (1, 0))
        stored = self.db.list_articles({})["items"][0]
        self.assertEqual(stored["title"], fixed["title"])
        self.assertEqual(stored["summary"], fixed["summary"])

    def test_enriched_article_replaces_longer_table_dump(self):
        stored = article()
        stored["content_text"] = "Содержательный абзац.\nТариф\nЭталон\n990\nИдеальный\n1 320\nУмный двор\n770"
        stored["summary"] = stored["content_text"]
        self.db.save_articles([stored])
        cleaned = article()
        cleaned["content_text"] = "Содержательный абзац без таблицы."
        cleaned["summary"] = cleaned["content_text"]
        cleaned["replace_content"] = True
        self.db.save_articles([cleaned])
        saved = self.db.get_articles([1])[0]
        self.assertEqual(saved["content_text"], cleaned["content_text"])
        self.assertEqual(saved["summary"], cleaned["summary"])

    def test_generic_refresh_does_not_erase_existing_meaningful_summary(self):
        stored = article()
        stored["summary"] = "Сохранённый содержательный анонс статьи."
        stored["content_text"] = stored["summary"]
        self.db.save_articles([stored])
        incoming = article()
        incoming["summary"] = "Подробнее"
        incoming["content_text"] = "Подробнее"
        self.db.save_articles([incoming])
        saved = self.db.list_articles({})["items"][0]
        self.assertEqual(saved["summary"], stored["summary"])

    def test_legacy_generic_summary_immediately_uses_stored_full_text(self):
        stored = article()
        self.db.save_articles([stored])
        with self.db.connect() as connection:
            connection.execute(
                "UPDATE articles SET summary='Подробнее', content_text=? WHERE id=1",
                ("Полный текст статьи уже сохранён и должен отображаться без перехода в оригинал.",),
            )
        saved = self.db.list_articles({})["items"][0]
        self.assertEqual(saved["summary"], "Полный текст статьи уже сохранён и должен отображаться без перехода в оригинал.")
        self.assertNotIn("content_text", saved)

    def test_reclassify_compacts_legacy_schedule_preview(self):
        stored = article()
        self.db.save_articles([stored])
        schedule = """График работы на новогодние праздники:
        Абонентский отдел:
        с 31.12.2026 по 10.01.2027 - выходной
        Офис Кантемирова, д. 23
        31.12.2026 - с 09:00 до 16:00
        01 и 02 января - выходной
        03 января - с 09:00 до 18:00
        07 января - с 09:00 до 18:00"""
        with self.db.connect() as connection:
            connection.execute("UPDATE articles SET summary=?, content_text=? WHERE id=1", (schedule, schedule))
        result = self.db.reclassify_existing()
        self.assertEqual(result["updated"], 1)
        saved = self.db.list_articles({})["items"][0]
        self.assertEqual(
            saved["summary"],
            "График работы на новогодние праздники.\n\nПолное расписание — в оригинале материала.",
        )
        self.assertNotIn("09:00", saved["summary"])

    def test_favorite_ids_filter(self):
        self.db.save_articles([article(), article(2, "Домофон и СКУД", "https://habr.com/ru/post/2/")])
        result = self.db.list_articles({"ids": [1]})
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["id"], 1)

    def test_empty_favorites_return_nothing(self):
        self.db.save_articles([article()])
        self.assertEqual(self.db.list_articles({"ids": []})["total"], 0)

    def test_scope_filter_and_translation_are_preserved(self):
        self.db.save_articles([article(), foreign_article()])
        international = self.db.list_articles({"scope": "international"})
        self.assertEqual(international["total"], 1)
        self.assertEqual(international["items"][0]["translation_status"], "pending")
        article_id = international["items"][0]["id"]
        self.db.save_translation(article_id, "Датчик Matter для умного дома", "Русский анонс", "Русский текст")
        self.db.save_articles([foreign_article()])
        translated = self.db.list_articles({"scope": "international", "q": "Русский"})
        self.assertEqual(translated["total"], 1)
        self.assertEqual(translated["items"][0]["translation_status"], "translated")
        self.assertEqual(translated["items"][0]["title_ru"], "Датчик Matter для умного дома")
        self.assertEqual(self.db.list_articles({"scope": "russia"})["total"], 1)

    def test_pending_and_failed_translations_are_retried(self):
        self.db.save_articles([foreign_article()])
        article_id = self.db.pending_translations()[0]["id"]
        self.db.fail_translation(article_id, "temporary")
        pending = self.db.pending_translations()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["translation_status"], "failed")
        self.assertEqual(self.db.stats()["translation_issues"][0]["translation_error"], "temporary")

    def test_recent_digest_mixes_scopes_without_read_marks(self):
        self.db.save_articles([article(), foreign_article()])
        selected = self.db.recent_for_digest(4)
        self.assertEqual(len(selected), 2)
        self.assertEqual({item["scope"] for item in selected}, {"russia", "international"})

    def test_reclassification_preserves_generic_programming(self):
        self.db.save_articles([
            article(),
            article(2, "API и SDK для интеграции контроллера", "https://habr.com/ru/post/2/"),
        ])
        result = self.db.reclassify_existing()
        self.assertEqual(result["removed"], 0)
        self.assertEqual(self.db.stats()["articles"], 2)

    def test_filtered_digest_uses_period_scope_and_multiple_tags(self):
        now = datetime.now(timezone.utc)
        fresh = article()
        fresh["published_at"] = (now - timedelta(hours=2)).isoformat()
        old = article(2, "Домофон и СКУД", "https://habr.com/ru/post/2/")
        old["published_at"] = (now - timedelta(days=10)).isoformat()
        old["tags"] = ["домофония_и_СКУД"]
        foreign = foreign_article()
        foreign["published_at"] = (now - timedelta(hours=3)).isoformat()
        self.db.save_articles([fresh, old, foreign])
        week = self.db.filtered_for_digest({"period": "week", "scope": "all", "tags": []})
        self.assertEqual(len(week), 2)
        tagged = self.db.filtered_for_digest({"period": "month", "scope": "russia", "tags": ["протоколы_и_DIY", "домофония_и_СКУД"]})
        self.assertEqual(len(tagged), 2)
        international = self.db.filtered_for_digest({"period": "month", "scope": "international", "tags": []})
        self.assertEqual([item["scope"] for item in international], ["international"])
        both_types = self.db.filtered_for_digest({
            "period": "month", "scope": "all", "tags": [],
            "content_types": ["industry", "ux"],
        })
        self.assertEqual(len(both_types), 3)
        industry_only = self.db.filtered_for_digest({
            "period": "month", "scope": "all", "tags": [], "content_types": ["industry"],
        })
        self.assertEqual({item["content_type"] for item in industry_only}, {"industry"})
        legacy_ux = self.db.filtered_for_digest({
            "period": "month", "scope": "all", "tags": [], "content_type": "ux",
        })
        self.assertEqual({item["content_type"] for item in legacy_ux}, {"ux"})


    def test_image_source_and_virtual_hobby_filters(self):
        regular = article()
        regular["source"] = "Хабр"
        retro = article(2, "Heroes of Might and Magic II для ZX Evolution", "https://example.com/retro")
        retro.update(source="Ретро-блог", content_type="industry", tags=["ретро_и_хобби"], image_url="https://example.com/retro.jpg")
        self.db.save_articles([regular, retro])
        filtered = self.db.list_articles({"source": "Ретро-блог"})
        self.assertEqual(filtered["total"], 1)
        self.assertEqual(filtered["items"][0]["image_url"], "https://example.com/retro.jpg")
        hobby = self.db.list_articles({"content_type": "hobby"})
        self.assertEqual([item["title"] for item in hobby["items"]], [retro["title"]])
        digest = self.db.filtered_for_digest({"period": "all", "scope": "all", "content_types": ["hobby"], "tags": []})
        self.assertEqual([item["source"] for item in digest], ["Ретро-блог"])
        retro["image_url"] = "https://example.com/retro-new.jpg"
        self.db.save_articles([retro])
        self.assertEqual(self.db.list_articles({"source": "Ретро-блог"})["items"][0]["image_url"], "https://example.com/retro-new.jpg")

    def test_multiple_source_type_and_tag_filters_use_or_within_each_group(self):
        regular = article()
        foreign = foreign_article()
        retro = article(3, "Heroes of Might and Magic II для ZX Evolution", "https://example.com/retro")
        retro.update(source="Ретро-блог", content_type="industry", tags=["ретро_и_хобби"])
        self.db.save_articles([regular, foreign, retro])
        selected = self.db.list_articles({
            "source": ["Хабр", "International"],
            "content_type": ["ux", "industry"],
            "tag": ["протоколы_и_DIY", "железо_и_датчики"],
        })
        self.assertEqual({item["source"] for item in selected["items"]}, {"Хабр", "International"})
        types = self.db.list_articles({"content_type": ["ux", "hobby"]})
        self.assertEqual({item["source"] for item in types["items"]}, {"Хабр", "Ретро-блог"})
        sources = self.db.list_articles({"source": ["Хабр", "Ретро-блог"]})
        self.assertEqual({item["source"] for item in sources["items"]}, {"Хабр", "Ретро-блог"})

    def test_source_exclusion_combines_with_inclusion(self):
        self.db.save_articles([article(), foreign_article()])
        excluded = self.db.list_articles({"exclude_source": ["International"]})
        self.assertEqual([item["source"] for item in excluded["items"]], ["Хабр"])
        combined = self.db.list_articles({
            "source": ["Хабр", "International"], "exclude_source": ["International"],
        })
        self.assertEqual([item["source"] for item in combined["items"]], ["Хабр"])
        legacy = self.db.list_articles({"exclude_source": "Хабр"})
        self.assertEqual([item["source"] for item in legacy["items"]], ["International"])

    def test_reclassify_removes_stored_service_pages_and_cleans_titles(self):
        service = article(2, "Дополнительные услуги", "https://televox.online/novosti/dopolnitelnye-uslugi.html")
        cabinet = article(3, "Личный кабинет", "https://televox.online/cabinet")
        service_path = article(4, "Информация для абонентов", "https://televox.online/dopolnitelnye-uslugi/")
        dated = article(5, "Новая домофония 16 декабря 2026", "https://televox.online/novosti/real.html")
        legitimate = article(6, "Дополнительные услуги для умного дома: обзор", "https://televox.online/novosti/review.html")
        self.db.save_articles([service, cabinet, service_path, dated, legitimate])
        result = self.db.reclassify_existing()
        self.assertEqual(result["removed"], 3)
        remaining = self.db.list_articles({})["items"]
        self.assertEqual({item["title"] for item in remaining}, {"Новая домофония", legitimate["title"]})

    def test_reclassify_requeues_only_outdated_technical_translations_once(self):
        technical = foreign_article()
        technical.update(title="Heroes II Ported to the ZX Evolution", url="https://example.com/zx")
        regular = foreign_article()
        regular.update(title="A new smart home sensor", url="https://example.com/sensor")
        self.db.save_articles([technical, regular])
        self.db.save_translation(1, "Heroes II войдёт в ZX Evolution", "Старый перевод", "Старый текст")
        self.db.save_translation(2, "Новый датчик умного дома", "Перевод", "Текст")
        first = self.db.reclassify_existing()
        self.assertEqual(first["translation_requeued"], 1)
        rows = {item["id"]: item for item in self.db.list_articles({"scope": "international"})["items"]}
        self.assertEqual(rows[1]["translation_status"], "pending")
        self.assertEqual(rows[1]["title_ru"], "")
        self.assertEqual(rows[2]["translation_status"], "translated")
        self.db.save_translation(1, "Heroes II портировано на ZX Evolution", "Новый перевод", "Новый текст")
        second = self.db.reclassify_existing()
        self.assertEqual(second["translation_requeued"], 0)
        self.assertEqual(self.db.list_articles({"ids": [1]})["items"][0]["title_ru"], "Heroes II портировано на ZX Evolution")

    def test_parser_refresh_revision_forces_one_catch_up(self):
        self.db.set_setting("source_catalog_fingerprint", "old")
        self.db.reclassify_existing()
        self.assertEqual(self.db.get_setting("source_catalog_fingerprint"), "")
        self.db.set_setting("source_catalog_fingerprint", "current")
        self.db.reclassify_existing()
        self.assertEqual(self.db.get_setting("source_catalog_fingerprint"), "current")

    def test_comments_are_deduplicated_updated_and_limited(self):
        self.db.save_articles([article(), article(2, "Домофон и СКУД", "https://habr.com/ru/post/2/")])
        comments = [{
            "external_id": str(index), "author_name": f"user{index}", "text": f"comment {index}",
            "url": f"https://habr.com/ru/post/1/#comment_{index}",
            "published_at": f"2026-12-{index:02d}T10:00:00+00:00", "parent_external_id": "",
        } for index in range(1, 13)]
        self.assertEqual(self.db.save_comments(1, comments, total=12), 10)
        updated = dict(comments[0], text="updated text")
        self.db.save_comments(1, [updated], total=12)
        result = self.db.list_comments(1, limit=100)
        self.assertEqual(len(result["items"]), 10)
        self.assertEqual(result["count"], 12)
        self.assertEqual(result["items"][0]["external_id"], "10")
        first = self.db.list_comments(1)
        self.assertNotIn("email", first["items"][0])
        with self.db.connect() as connection:
            stored_first = connection.execute("SELECT text FROM comments WHERE article_id=1 AND external_id='1'").fetchone()[0]
        self.assertEqual(stored_first, "updated text")
        self.db.save_comments(2, [dict(comments[0], external_id="other")], total=1)
        self.assertEqual(len(self.db.list_comments(2)["items"]), 1)
        self.assertEqual(len(self.db.list_comments(1)["items"]), 10)
        self.assertEqual(self.db.stats()["stored_comments"], 11)
        self.assertEqual(self.db.stats()["articles_with_comments"], 2)
        metadata = self.db.list_articles({"ids": [1]})["items"][0]
        self.assertEqual(metadata["comment_count"], 12)
        self.assertEqual(metadata["comments_status"], "ok")

    def test_comment_candidates_skip_unsupported_and_telegram(self):
        telegram = article(2, "Пост девелопера", "https://t.me/developer/1")
        wordpress = article(3, "Новость WordPress", "https://example.com/news/1")
        self.db.save_articles([article(), telegram, wordpress])
        self.db.mark_comments(3, "unsupported")
        candidates = self.db.comment_candidates(10)
        self.assertEqual([item["id"] for item in candidates], [1])
        self.assertIsNone(self.db.list_comments(999))


if __name__ == "__main__":
    unittest.main()
