import unittest

from app.classifier import classify, title_key


class ClassifierTests(unittest.TestCase):
    def test_intercom_is_relevant_and_tagged(self):
        result = classify("Новый IP-домофон для МКД", "Распознавание лиц и СКУД")
        self.assertTrue(result["relevant"])
        self.assertIn("домофония_и_СКУД", result["tags"])

    def test_diy_article_gets_ux_type(self):
        result = classify("Опыт прошивки Zigbee-шлюза", "Своими руками, обзор и баги")
        self.assertEqual(result["content_type"], "ux")
        self.assertIn("протоколы_и_DIY", result["tags"])

    def test_unrelated_smart_contract_is_rejected(self):
        self.assertFalse(classify("Умный контракт и криптовалюта", "Блокчейн-игра")["relevant"])

    def test_title_normalization(self):
        self.assertEqual(title_key("Умный дом: обзор!"), title_key("умный дом обзор"))


if __name__ == "__main__":
    unittest.main()
