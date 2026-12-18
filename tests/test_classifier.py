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

    def test_unrelated_material_is_kept_as_miscellaneous(self):
        result = classify("Умный контракт и криптовалюта", "Блокчейн-игра")
        self.assertTrue(result["relevant"])
        self.assertEqual(result["tags"], ["разное"])

    def test_programming_without_property_context_is_kept(self):
        result = classify(
            "Разрабатываем API и SDK для интеграции контроллера",
            "Автоматизация тестирования, hardware platform и CI для программистов",
        )
        self.assertTrue(result["relevant"])
        self.assertEqual(result["tags"], ["железо_и_датчики", "протоколы_и_DIY"])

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

    def test_programming_threads_remain_visible(self):
        programming = classify("Thread pools in Java", "API, SDK и автоматизация тестирования")
        self.assertTrue(programming["relevant"])
        self.assertEqual(programming["tags"], ["протоколы_и_DIY"])
        self.assertTrue(classify("Thread protocol for smart home sensors", "Matter and Zigbee")["relevant"])

    def test_smart_home_operator_brands_are_classified(self):
        intercom = classify("РосДомофон представил обновление", "Новые функции приложения")
        hardware = classify("HiTE PRO представил новинку", "Беспроводное управление освещением")
        self.assertIn("домофония_и_СКУД", intercom["tags"])
        self.assertIn("железо_и_датчики", hardware["tags"])

    def test_retro_zx_game_is_hobby_not_hardware(self):
        result = classify(
            "Heroes of Might and Magic II ported to the ZX Evolution",
            "A completed retro game port for the ZX Spectrum community",
            "The release uses retro hardware and an emulator",
        )
        self.assertTrue(result["relevant"])
        self.assertEqual(result["tags"], ["ретро_и_хобби"])
        self.assertNotIn("железо_и_датчики", result["tags"])
        self.assertIn(result["content_type"], {"industry", "ux"})

    def test_title_normalization(self):
        self.assertEqual(title_key("Умный дом: обзор!"), title_key("умный дом обзор"))


if __name__ == "__main__":
    unittest.main()
