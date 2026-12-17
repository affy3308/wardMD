CATEGORY_KEYWORDS = {
    "железо_и_датчики": {
        "контроллер", "реле", "шлюз", "датчик", "сенсор", "умный замок", "счетчик", "счётчик",
        "камера", "видеокамера", "домофон", "вызывная панель", "термостат", "терморегулятор",
        "привод", "клапан", "устройство", "оборудование", "hardware", "sensor", "controller",
        "gateway", "smart lock", "camera", "meter", "esp32", "esp8266", "raspberry pi",
        "smart hub", "doorbell", "video doorbell", "motion sensor", "leak sensor", "smart switch",
        "smart thermostat", "access controller", "nvr", "connected device", "smart device",
    },
    "протоколы_и_DIY": {
        "zigbee", "matter", "thread", "z-wave", "zwave", "lorawan", "lora", "modbus", "ble",
        "bluetooth", "wi-fi", "wifi", "knх", "knx", "bacnet", "mqtt", "esphome", "home assistant",
        "sprut.hub", "spruthub", "wiren board", "openhab", "прошивка", "api", "sdk",
        "локальное управление", "diy", "сделай сам", "автоматизация", "protocol", "firmware",
        "zigbee2mqtt", "zha", "home automation", "local control", "custom firmware", "integration",
    },
    "домофония_и_СКУД": {
        "домофон", "домофония", "ip-домофон", "ип домофон", "скуд", "контроль доступа",
        "управление доступом", "распознавание лиц", "face id", "пропуск", "брелок", "шлагбаум",
        "турникет", "калитка", "видеонаблюдение мкд", "видеонаблюдение", "access control",
        "intercom", "door phone", "bas-ip", "bas ip", "sigur", "сиура", "мажордом",
        "smart intercom", "video intercom", "biometric", "face recognition", "video surveillance",
        "license plate recognition", "turnstile", "smart doorbell",
    },
    "приложения_ЖКХ": {
        "жкх", "жку", "управляющая компания", "управляющей компании", "суперапп", "приложение жителя",
        "приложение для жк", "оплата жку", "квитанция", "заявка жителя", "диспетчерская",
        "мобильное приложение", "ux", "ui", "интерфейс", "навязывание сервисов", "подписка",
        "гис жкх", "дом госуслуги", "проптех", "proptech", "tenant app", "resident app",
        "resident experience", "property management app", "utility billing", "housing services",
    },
    "бизнес_и_рынок": {
        "proptech", "проптех", "девелопер", "девелопмент", "застройщик", "рынок недвижимости",
        "умное здание", "умный город", "smart building", "smart city", "bms", "диспетчеризация",
        "сделка", "инвестиции", "стартап", "монетизация", "аналитика рынка", "цифровизация жкх",
        "цифровой дом", "цифровой жк", "умная квартира", "smart apartment", "real estate tech",
        "building automation", "energy management", "digital building", "connected building",
    },
}

UX_KEYWORDS = {
    "отзыв", "опыт", "разбор", "кейс", "баг", "ошибка", "проблема", "боль", "интерфейс", "ux",
    "ui", "жильцы", "жители", "пользователь", "взлом", "уязвимость", "своими руками", "diy",
    "прошивка", "навязывание", "монетизация", "не работает", "гайд", "обзор приложения",
    "review", "hands-on", "teardown", "tutorial", "guide", "how-to", "bug", "issue",
    "vulnerability", "cve", "exploit", "hack", "user experience", "case study", "reverse engineering",
}

INDUSTRY_KEYWORDS = {
    "анонс", "релиз", "представил", "представила", "новое устройство", "новый датчик", "обзор железа",
    "характеристики", "протокол", "контроллер", "шлюз", "платформа", "bms", "стандарт", "сделка",
    "инвестиции", "рынок", "оборудование", "release", "announces", "hardware", "launches",
    "unveils", "specification", "certified", "certification", "standard", "partnership", "funding",
}

RELEVANCE_KEYWORDS = set().union(*CATEGORY_KEYWORDS.values()) | {
    "умный дом", "умная квартира", "умное здание", "умный жилой комплекс", "умный жк", "smart home",
    "интернет вещей", "iot", "iiot", "автоматизация здания", "автоматизация дома", "жилой комплекс",
    "жилищные сервисы", "домовая автоматика", "квартирография", "proptech", "проптех",
    "connected home", "home automation", "internet of things", "smart housing", "intelligent building",
}

STOP_WORDS = {
    "умный контракт", "smart contract", "криптовалюта", "блокчейн-игра", "торговый робот",
    "умные часы для детей", "фитнес-браслет", "игровая консоль",
}

SEARCH_QUERIES = [
    "умный дом", "интернет вещей", "PropTech", "цифровизация ЖКХ", "умная квартира",
    "домофон", "СКУД", "видеонаблюдение МКД", "Zigbee", "Matter Thread", "LoRaWAN",
    "Home Assistant", "ESPHome", "Wiren Board", "Sprut.hub", "BMS диспетчеризация",
    "приложение ЖКХ", "умное здание", "умный город", "застройщик технологии",
]


def source(name: str, url: str, *, country: str = "RU", language: str = "ru", kind: str = "auto") -> dict:
    return {
        "name": name,
        "url": url,
        "country": country,
        "language": language,
        "scope": "russia" if country == "RU" else "international",
        "kind": kind,
    }


SOURCES = [
    source("Хабр — DIY", "https://habr.com/ru/rss/hubs/diy/", kind="rss"),
    source("Хабр — IoT", "https://habr.com/ru/rss/hubs/internet_of_things/", kind="rss"),
    source("Хабр — ИБ", "https://habr.com/ru/rss/hubs/infosecurity/", kind="rss"),
    source("VC.ru", "https://vc.ru/rss/all", kind="rss"),
    source("Sprut.ai", "https://sprut.ai/rss", kind="rss"),
    source("iXBT.live", "https://www.ixbt.live/blog/"),
    source("IoT.ru", "https://iot.ru/"),
    source("Беспроводные технологии", "https://wireless-e.ru/"),
    source("СКУД / Системы безопасности", "https://secuteck.ru/"),
    source("All-over-IP", "https://www.all-over-ip.ru/"),
    source("Блог АВОК", "https://abok.ru/"),
    source("ICT.Moscow", "https://ict.moscow/news/"),
    source("Единый ресурс застройщиков", "https://erzrf.ru/news"),
    source("РосКвартал", "https://roskvartal.ru/blog"),
    source("ForConstruction", "https://forconstruction.ru/"),
    source("Wiren Board", "https://wirenboard.com/ru/blog/"),
    source("Larnitech", "https://larnitech.ru/blog/"),
    source("iRidi", "https://iridi.com/ru/blog/"),
    source("Sputnik", "https://sputnik.systems/"),
    source("Уфанет", "https://ufanet.ru/news/"),
    source("Rubetek", "https://rubetek.com/news/"),
    source("Ростелеком — пресс-центр", "https://www.company.rt.ru/press/news_fill/"),
    source("Ростелеком Ключ", "https://key.rt.ru/"),
    source("Macroscop", "https://macroscop.com/ru/news/"),
    source("Trassir", "https://trassir.ru/news/"),
    source("Aqara Russia", "https://aqara.ru/feed/", kind="rss"),
    source("Яндекс — Блог Алисы", "https://alice.yandex.ru/blog"),
    source("SberDevices на Хабре", "https://habr.com/ru/rss/companies/sberdevices/", kind="rss"),
    source("Home Assistant", "https://www.home-assistant.io/atom.xml", country="INT", language="en", kind="rss"),
    source("Connectivity Standards Alliance", "https://csa-iot.org/newsroom/", country="US", language="en"),
    source("Hackster.io", "https://www.hackster.io/news", country="US", language="en"),
    source("Hackaday", "https://hackaday.com/feed/", country="US", language="en", kind="rss"),
]

RSS_FEEDS = [item for item in SOURCES if item["kind"] == "rss"]
VC_SECTIONS = ["tech", "realty", "services", "life"]
