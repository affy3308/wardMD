import re
import unicodedata

from app.keywords import CATEGORY_KEYWORDS, INDUSTRY_KEYWORDS, RELEVANCE_KEYWORDS, STOP_WORDS, UX_KEYWORDS


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "").lower().replace("ё", "е")
    return re.sub(r"\s+", " ", value).strip()


def title_key(value: str) -> str:
    return re.sub(r"[^0-9a-zа-я]+", "", normalize_text(value))


def _contains(text: str, phrase: str) -> bool:
    normalized = normalize_text(phrase)
    if " " in normalized or "-" in normalized or "." in normalized:
        return normalized in text
    return re.search(rf"(?<![0-9a-zа-я]){re.escape(normalized)}(?![0-9a-zа-я])", text) is not None


def classify(title: str, summary: str = "", content: str = "") -> dict:
    haystack = normalize_text(" ".join((title, summary, content[:12000])))
    if any(_contains(haystack, word) for word in STOP_WORDS) and not any(
        _contains(haystack, phrase) for phrase in ("умный дом", "smart home", "жкх", "домофон", "скуд")
    ):
        return {"relevant": False, "content_type": "industry", "tags": []}

    relevant = any(_contains(haystack, phrase) for phrase in RELEVANCE_KEYWORDS)
    if not relevant and any(_contains(haystack, phrase) for phrase in ("matter", "thread")):
        protocol_context = (
            "smart home", "smart building", "home automation", "умный дом", "умное здание",
            "протокол", "protocol", "zigbee", "iot", "internet of things", "sensor", "датчик",
            "device", "устройство", "connectivity standards alliance",
        )
        relevant = any(_contains(haystack, phrase) for phrase in protocol_context)
    if not relevant:
        return {"relevant": False, "content_type": "industry", "tags": []}

    tags = []
    for category, phrases in CATEGORY_KEYWORDS.items():
        if any(_contains(haystack, phrase) for phrase in phrases):
            tags.append(category)

    ux_score = sum(1 for phrase in UX_KEYWORDS if _contains(haystack, phrase))
    industry_score = sum(1 for phrase in INDUSTRY_KEYWORDS if _contains(haystack, phrase))
    content_type = "ux" if ux_score > industry_score else "industry"
    return {"relevant": True, "content_type": content_type, "tags": tags or ["proptech_и_девелопмент"]}
