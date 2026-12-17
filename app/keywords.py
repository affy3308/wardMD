CATEGORY_KEYWORDS = {
    "proptech_и_девелопмент": {
        "proptech", "проптех", "contech", "контех", "property technology", "real estate tech",
        "construction technology", "девелопер", "девелопмент", "застройщик", "цифровизация недвижимости",
        "цифровизация строительства", "цифровая трансформация девелопера", "bim", "тим", "цифровой двойник",
        "квартирография", "геоаналитика", "управление строительством", "технологии строительства",
        "домиленд", "domyland", "ujin", "profitbase", "диспетчер 24", "oico", "becar",
    },
    "умные_здания_и_BMS": {
        "умное здание", "умный офис", "smart building", "intelligent building", "digital building",
        "connected building", "bms", "bems", "building management system", "building automation",
        "building controls", "автоматизация здания", "диспетчеризация", "диспетчеризация здания",
        "energy management", "facility management", "smart infrastructure", "инженерные системы здания",
        "hvac", "умное освещение", "smart lighting", "building energy", "building operations",
    },
    "эксплуатация_и_УК": {
        "эксплуатация здания", "эксплуатация жк", "эксплуатация недвижимости", "управляющая компания",
        "управляющей компании", "управляющей организации", "property management", "facility operations",
        "building maintenance", "заявка жителя", "аварийная заявка", "диспетчерская", "работа ук",
        "эксплуатация мкд", "обслуживание здания", "управление объектом", "asset intelligence",
    },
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
        "bluetooth", "wi-fi", "wifi", "knx", "bacnet", "mqtt", "esphome", "home assistant",
        "sprut.hub", "spruthub", "wiren board", "openhab", "прошивка", "api", "sdk",
        "локальное управление", "diy", "сделай сам", "автоматизация", "protocol", "firmware",
        "zigbee2mqtt", "zha", "home automation", "local control", "custom firmware", "integration",
        "osdp", "onvif",
    },
    "домофония_и_СКУД": {
        "домофон", "домофония", "ip-домофон", "ип домофон", "скуд", "контроль доступа",
        "управление доступом", "распознавание лиц", "face id", "пропуск", "брелок", "шлагбаум",
        "турникет", "калитка", "видеонаблюдение мкд", "видеонаблюдение", "access control",
        "intercom", "door phone", "bas-ip", "bas ip", "sigur", "сиура", "мажордом",
        "smart intercom", "video intercom", "biometric", "face recognition", "video surveillance",
        "license plate recognition", "turnstile", "smart doorbell", "mobile credentials", "osdp",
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

# Only subject-specific terms admit an article. Generic words such as API, SDK,
# controller, integration and automation remain available for tagging afterwards.
RELEVANCE_KEYWORDS = {
    "proptech", "проптех", "contech", "контех", "property technology", "real estate tech",
    "real estate technology", "construction technology", "цифровизация недвижимости",
    "цифровизация строительства", "цифровизация жкх", "цифровой дом", "цифровой жк",
    "умный дом", "умная квартира", "умное здание", "умный жилой комплекс", "умный жк",
    "smart home", "smart apartment", "smart building", "smart city", "умный город", "intelligent building", "digital building",
    "connected building", "smart housing", "connected home", "home automation", "building automation",
    "bms", "bems", "building management system", "building controls", "smart infrastructure",
    "автоматизация здания", "автоматизация дома", "домовая автоматика", "диспетчеризация",
    "facility management", "property management", "building operations", "building maintenance",
    "жкх", "жку", "гис жкх", "дом госуслуги", "управляющая компания", "управляющей компании",
    "управляющая организация", "управляющей организации", "приложение жителя", "приложение для жк",
    "жилищные сервисы", "эксплуатация мкд", "эксплуатация здания", "эксплуатация недвижимости",
    "домофон", "домофония", "ip-домофон", "intercom", "video intercom", "door phone",
    "вызывная панель", "скуд", "контроль доступа", "управление доступом", "access control",
    "mobile credentials", "видеонаблюдение", "video surveillance", "турникет", "turnstile",
    "умный замок", "smart lock", "video doorbell", "smart doorbell", "smart thermostat",
    "zigbee", "z-wave", "zwave", "lorawan", "knx", "bacnet", "modbus",
    "esphome", "home assistant", "sprut.hub", "spruthub", "wiren board", "openhab", "zigbee2mqtt",
    "osdp", "onvif", "bim", "цифровой двойник", "квартирография",
    "домиленд", "domyland", "ujin", "profitbase", "диспетчер 24", "oico", "becar",
}

STOP_WORDS = {
    "умный контракт", "smart contract", "криптовалюта", "блокчейн-игра", "торговый робот",
    "умные часы для детей", "фитнес-браслет", "игровая консоль",
}

SEARCH_QUERIES = [
    "PropTech", "цифровизация недвижимости", "цифровизация строительства", "умное здание",
    "BMS диспетчеризация", "эксплуатация здания технологии", "приложение ЖКХ", "Домиленд",
    "приложение для УК", "заявки жителей", "цифровые сервисы УК", "пропуск домофон", "умный дом",
    "умная квартира", "домофон", "СКУД", "видеонаблюдение МКД", "Zigbee", "Matter Thread",
    "Home Assistant", "Wiren Board", "умный город", "застройщик технологии",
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
    source("PropTech.Media", "https://feeds.tildaapi.com/api/getfeed/?feeduid=768052739921&recid=546451799&size=50&slice=1&sort%5Bdate%5D=desc", kind="tilda_feed"),
    source("Digital Developer", "https://digitaldeveloper.ru/"),
    source("Домиленд", "https://domyland.ru/news"),
    source("Ujin", "https://ujin.tech/feed/", kind="rss"),
    source("Profitbase", "https://blog.profitbase.ru/rss/", kind="rss"),
    source("Диспетчер 24 / OICO", "https://ds24.ru/news/update/"),
    source("Becar", "https://becar.pro/news/"),
    source("ПИК — Telegram", "https://t.me/s/pik_ru", kind="telegram"),
    source("ГК ФСК — Telegram", "https://t.me/s/gk_fsk", kind="telegram"),
    source("Первый ДСК — Telegram", "https://t.me/s/pervyidsk", kind="telegram"),
    source("STONE — Telegram", "https://t.me/s/stone_developer", kind="telegram"),
    source("А101 — Telegram", "https://t.me/s/gk_a101", kind="telegram"),
    source("Брусника — Telegram", "https://t.me/s/brusnikacompany", kind="telegram"),
    source("ДОМ.РФ Тех — Telegram", "https://t.me/s/domrf_tech", kind="telegram"),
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
    source("Smart Buildings Magazine", "https://smartbuildingsmagazine.com/news", country="GB", language="en"),
    source("SecurityInfoWatch — Access Control", "https://www.securityinfowatch.com/access-identity/access-control", country="US", language="en"),
    source("Memoori", "https://memoori.com/", country="GB", language="en"),
    source("Home Assistant", "https://www.home-assistant.io/atom.xml", country="INT", language="en", kind="rss"),
    source("Connectivity Standards Alliance", "https://csa-iot.org/newsroom/", country="US", language="en"),
    source("Hackster.io", "https://www.hackster.io/news", country="US", language="en"),
    source("Hackaday", "https://hackaday.com/feed/", country="US", language="en", kind="rss"),
]

RSS_FEEDS = [item for item in SOURCES if item["kind"] == "rss"]
VC_SECTIONS = ["tech", "realty", "services", "life"]
