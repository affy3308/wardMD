import html
import re


GENERIC_SUMMARY = re.compile(
    r"(?:подробнее|подробности|читать(?:\s+далее|\s+полностью)?|read(?:\s+more)?|learn\s+more|view\s+details|more)",
    re.I,
)
DATE_ONLY = re.compile(
    r"(?:\d{4}-\d{2}-\d{2}(?:[T ][^ ]+)?|\d{1,2}[.]\d{1,2}[.]\d{4}(?:г[.]?)?|\d{1,2}\s+[а-яё.]+\s+\d{4})(?:\s*,?\s*\d{1,2}:\d{2})?",
    re.I,
)
TIME = re.compile(r"(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d(?!\d)")
NUMERIC_DATA = re.compile(r"\d[\d\s]*(?:[.,]\d+)?\s*(?:₽|руб(?:\.|лей|ля)?|р[.]?|%)?", re.I)
DATE_OR_DAY = re.compile(
    r"\d{1,2}[.]\d{1,2}[.]\d{2,4}|\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)|выходной|ежедневно",
    re.I,
)
SENTENCE_END = re.compile(r"[.!?…][\"'»)\]]*$")


def preview_lines(value: str) -> list[str]:
    text = html.unescape(value or "").replace("\r\n", "\n").replace("\r", "\n")
    return [" ".join(line.split()).strip() for line in text.split("\n") if line.strip()]


def generic_summary(value: str) -> bool:
    text = " ".join((value or "").split()).strip(" \t\n\r.:;!…—–-→↗»")
    return not text or bool(GENERIC_SUMMARY.fullmatch(text))


def date_only_summary(value: str) -> bool:
    return bool(DATE_ONLY.fullmatch(" ".join((value or "").split())))


def schedule_line(value: str) -> bool:
    return bool(TIME.search(value) or (DATE_OR_DAY.search(value) and re.search(r"выходной|ежедневно", value, re.I)))


def numeric_data_line(value: str) -> bool:
    return bool(NUMERIC_DATA.fullmatch(value.strip()))


def data_dump(lines: list[str]) -> bool:
    if len(lines) < 4:
        return False
    schedules = sum(schedule_line(line) for line in lines)
    numeric = sum(numeric_data_line(line) for line in lines)
    short = sum(len(line) <= 80 for line in lines)
    return (schedules >= 3 or (schedules >= 2 and len(lines) >= 6)) or (len(lines) >= 6 and numeric >= 2 and short / len(lines) >= 0.55)


def truncate_preview(value: str, limit: int) -> str:
    value = value.strip()
    if len(value) <= limit:
        return value
    excerpt = value[:limit + 1]
    sentence_end = max(excerpt.rfind(mark) for mark in (".", "!", "?", "…", "\n"))
    if sentence_end >= limit // 2:
        return excerpt[:sentence_end + 1].strip()
    word_end = excerpt.rfind(" ", 0, limit)
    if word_end > 0:
        return excerpt[:word_end].rstrip(" ,;:—–-") + "…"
    return value


def compact_preview(value: str, limit: int = 700) -> str:
    lines = [line for line in preview_lines(value) if not generic_summary(line)]
    if not lines:
        return ""
    if data_dump(lines):
        schedules = sum(schedule_line(line) for line in lines)
        numeric = sum(numeric_data_line(line) for line in lines)
        kept = []
        for index, line in enumerate(lines):
            if schedule_line(line) or numeric_data_line(line):
                continue
            sentence = bool(SENTENCE_END.search(line)) and len(line) >= 20
            schedule_heading = schedules >= 3 and index == 0 and len(line) <= 240
            if not sentence and not schedule_heading:
                continue
            kept.append(line)
            if len(kept) >= 3:
                break
        if schedules >= 3 and kept:
            if kept[0].endswith(":"):
                kept[0] = kept[0][:-1].rstrip() + "."
            if len(kept) == 1:
                kept.append("Полное расписание — в оригинале материала.")
        if numeric >= 2 and not any(SENTENCE_END.search(line) for line in kept):
            return ""
        return truncate_preview("\n\n".join(kept), limit)
    return truncate_preview("\n\n".join(lines[:4]), limit)


def display_preview(summary: str, content: str = "", limit: int = 700) -> str:
    preview = compact_preview(summary, limit)
    if preview:
        return preview
    return compact_preview(content, limit)


def needs_article_enrichment(summary: str) -> bool:
    return generic_summary(summary) or date_only_summary(summary) or data_dump(preview_lines(summary))
