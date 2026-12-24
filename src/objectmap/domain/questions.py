"""Разбор вопроса обычными словами: что хочет человек и о каком предмете речь.

Это правила, а не языковая модель. Незнакомая фраза честно становится обычным поиском по словам.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .memory import normalize_text


@dataclass(frozen=True)
class Question:
    intent: str
    """find, route, count, contents, free, stale, unplaced, pending, changes, collect."""
    subjects: tuple[str, ...] = ()
    profile: str = "walking"
    days: int = 0
    rack: str | None = None
    level: str | None = None


_CART = re.compile(r"\b(?:с|на) (?:тележк\w*|тачк\w*|рохл\w*)|\bтележк\w*$")
_NOISE = re.compile(
    r"\b(?:пожалуйста|мне|меня|нам|нас|что такое|нужн\w*|надо|хочу|могу|можно|подскажи\w*|скажи\w*|покажи\w*|наш\w*|сейчас|ли|есть|у нас"
    r"|вообще|там|все|всё)\b"
)
_PLACE = re.compile(r"\b(?:стеллаж\w*|шкаф\w*|стойк\w*)\s*(?:№|номер)?\s*([a-zа-я]?-?\d+|[a-zа-я]\b)|\b(r\d+)\b")
_LEVEL = re.compile(r"\b(?:полк\w*|уров\w*|ярус\w*)\s*(?:№|номер)?\s*(\d+)|\b(\d+)(?:-?[а-я]{1,2})? (?:полк\w*|уров\w*|ярус\w*)|\bl(\d+)\b")
_RULES: tuple[tuple[str, str], ...] = (
    ("pending", r"(?:что|какие)?.*(?:ждет|ждут|ожида\w+|на) (?:проверк\w*|подтвержден\w*|решени\w*)|непроверенн\w* наблюдени\w*"),
    ("stale", r"(?:давно|долго) не (?:провер\w+|вид\w+|трог\w+)|устаре\w+|что (?:пора )?(?:провер\w+|перепровер\w+)"),
    ("unplaced", r"без (?:места|адреса)|не (?:имеет|имеют) места|не размещен\w*|неразмещен\w*|потерял\w*|что пропало"),
    ("changes", r"что (?:изменил\w*|поменял\w*|нового|произошло|переместил\w*|перенесл\w*|переложил\w*)|изменения (?:за|сегодня)"),
    ("free", r"свободн\w+|пуст\w+ (?:мест\w*|ячейк\w*|полк\w*)|куда (?:можно )?(?:положить|поставить|убрать)"),
    ("contents", r"^(?:а )?что (?:лежит|стоит|хранится|находится|внутри|в|на)\b|^содержимое\b|^состав\b"),
    ("collect", r"^(?:собери\w*|собрать|возьми\w*|взять|принеси\w*|набери\w*|список)\b[: ]*"),
    ("count", r"^(?:а )?сколько(?: штук)?(?: осталось| имеется| лежит| хранится)?\b"),
    (
        "route",
        r"^(?:а )?(?:как|куда) (?:пройти|дойти|добраться|проехать|доехать|попасть|идти|ехать)(?: до| ко?| за)?\b"
        r"|^(?:проведи\w*|отведи\w*|веди\w*|проложи\w*|построй\w*)(?: маршрут| путь| дорогу)?(?: до| ко?)?\b"
        r"|^(?:маршрут|путь|дорога)(?: до| ко?)\b",
    ),
    (
        "find",
        r"^(?:а )?(?:где|в каком месте)(?: тут)?(?: лежит| лежат| находится| находятся| стоит| стоят| хранится| хранятся| найти| взять)?\b",
    ),
    ("find", r"^(?:найди\w*|найти|ищу|поищи\w*|отыщи\w*)\b"),
)
_COMPILED = tuple((intent, re.compile(rule)) for intent, rule in _RULES)
_LATIN = str.maketrans("авсенкмортх", "abcehkmoptx")
_PERIODS = (("вчера", 2), ("недел", 7), ("месяц", 30))


def understand(text: str) -> Question:
    phrase = " ".join(re.sub(r"[?!«»\"]+", " ", normalize_text(text)).split()).strip(" .,")
    profile = "cart" if _CART.search(phrase) else "walking"
    phrase = " ".join(_NOISE.sub(" ", _CART.sub(" ", phrase)).split()) or phrase
    for intent, rule in _COMPILED:
        found = rule.search(phrase)
        if not found:
            continue
        rest = " ".join((phrase[: found.start()] + " " + phrase[found.end() :]).split()).strip(" ,.:-")
        if intent in ("contents", "free"):
            rack, level = _where(phrase)
            if intent == "contents" and rack is None and level is None:
                return Question("find", (rest,), profile) if rest else Question("contents")
            return Question(intent, rack=rack, level=level)
        if intent == "changes":
            return Question(intent, days=next((days for word, days in _PERIODS if word in phrase), 1))
        if intent == "collect":
            return Question(intent, listed(rest), profile)
        if intent in ("find", "count", "route"):
            return Question(intent, (rest,) if rest else (), profile)
        return Question(intent)
    if "," in phrase or "\n" in text:
        parts = listed(text)
        if len(parts) > 1:
            return Question("collect", parts, profile)
    return Question("find", (phrase,) if phrase else (), profile)


def listed(text: str) -> tuple[str, ...]:
    """Перечень через запятую, точку с запятой, новую строку или союз «и»."""
    parts = (re.sub(r"^\s*(?:\d+[.)]|[-•*])\s*", "", part) for part in re.split(r"[,;\n]| и ", text))
    return tuple(dict.fromkeys(p for part in parts if (p := " ".join(part.split()).strip(" ."))))


def _where(phrase: str) -> tuple[str | None, str | None]:
    rack, level = _PLACE.search(phrase), _LEVEL.search(phrase)
    code = next((g for g in rack.groups() if g), None) if rack else None
    # Буквы стеллажа одинаковы на вид в обеих раскладках: «шкаф А» и «шкаф A» — одно и то же.
    code = code.translate(_LATIN) if code else None
    number = next((g for g in level.groups() if g), None) if level else None
    return code, number


# Окончания от длинных к коротким: основа нужна только для поиска по вхождению, а не для разбора слова.
_LISTED = """
иями ями ами ией иям ием иях ого его ому ему ыми ими ева ой ей ый ий ая яя ое ее ые ие ую юю ых их ым им ом ем ам ям ах ях
ов ев ек ок ию ия ии ью а я о е ы и у ю ь й
"""
_ENDINGS = tuple(_LISTED.split())


def stem(word: str) -> str:
    """Основа русского слова: «краску», «краски» и «краска» дают одно и то же. Коды с цифрами не меняются."""
    if not re.fullmatch(r"[а-я]+", word):
        return word
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word
