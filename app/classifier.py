import re
import unicodedata

from app.keywords import CATEGORY_KEYWORDS, INDUSTRY_KEYWORDS, UX_KEYWORDS


RETRO_HOBBY_KEYWORDS = {
    "heroes of might and magic", "zx evolution", "zx spectrum", "ретро", "ретроигра",
    "retro game", "retro gaming", "ретро компьютер", "retro computer", "8-bit", "8 bit",
    "эмулятор", "emulator", "demoscene", "демосцена",
}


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
    lead = normalize_text(" ".join((title, summary)))
    if any(_contains(lead, phrase) for phrase in RETRO_HOBBY_KEYWORDS):
        tags = ["ретро_и_хобби"]
    else:
        tags = []
        for category, phrases in CATEGORY_KEYWORDS.items():
            if any(_contains(haystack, phrase) for phrase in phrases):
                tags.append(category)

    ux_score = sum(1 for phrase in UX_KEYWORDS if _contains(haystack, phrase))
    industry_score = sum(1 for phrase in INDUSTRY_KEYWORDS if _contains(haystack, phrase))
    content_type = "ux" if ux_score > industry_score else "industry"
    return {"relevant": True, "content_type": content_type, "tags": tags or ["разное"]}
