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

    def test_programming_without_property_context_is_rejected(self):
        result = classify(
            "Разрабатываем API и SDK для интеграции контроллера",
            "Автоматизация тестирования, hardware platform и CI для программистов",
        )
        self.assertFalse(result["relevant"])

    def test_proptech_bms_and_management_company_are_relevant(self):
        proptech = classify("PropTech-платформа для девелопера", "Цифровизация продаж недвижимости")
        bms = classify("BMS для офисного здания", "Building automation и диспетчеризация HVAC")
        management = classify("Приложение для управляющей компании", "Заявки жителей и эксплуатация МКД")
        self.assertTrue(proptech["relevant"])
        self.assertIn("proptech_и_девелопмент", proptech["tags"])
        self.assertTrue(bms["relevant"])
        self.assertIn("умные_здания_и_BMS", bms["tags"])
        self.assertTrue(management["relevant"])
        self.assertIn("эксплуатация_и_УК", management["tags"])

    def test_programming_threads_are_not_iot_protocol(self):
        self.assertFalse(classify("Thread pools in Java", "API, SDK и автоматизация тестирования")["relevant"])
        self.assertTrue(classify("Thread protocol for smart home sensors", "Matter and Zigbee")["relevant"])

    def test_title_normalization(self):
        self.assertEqual(title_key("Умный дом: обзор!"), title_key("умный дом обзор"))


if __name__ == "__main__":
    unittest.main()
