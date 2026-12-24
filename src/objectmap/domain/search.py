"""Подсказки, когда точный поиск ничего не нашёл: чужая раскладка и опечатки.

Слова с цифрами не исправляются никогда: P-014 и P-015 отличаются одним знаком, но это разные предметы.
"""

from __future__ import annotations

from collections.abc import Iterable

_KEYS = dict(zip("qwertyuiop[]asdfghjkl;'zxcvbnm,.`", "йцукенгшщзхъфывапролджэячсмитьбюе", strict=True))
SHORTEST_FUZZY = 4
TWO_ERRORS_FROM = 8


def other_layout(text: str) -> str | None:
    """«rhfcrf», набранная вместо «краска». None, если в тексте уже есть кириллица или менять нечего."""
    if any("а" <= c <= "я" for c in text):
        return None
    changed = "".join(_KEYS.get(c, c) for c in text)
    return changed if changed != text else None


def distance(a: str, b: str, limit: int) -> int:
    """Число правок: замена, пропуск, лишняя буква, соседние буквы переставлены. Больше предела — limit + 1."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before: list[int] = []
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        following = [i]
        for j, y in enumerate(b, 1):
            best = min(row[j] + 1, following[j - 1] + 1, row[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                best = min(best, before[j - 2] + 1)
            following.append(best)
        if min(following) > limit:
            return limit + 1
        before, row = row, following
    return row[-1]


def _word_errors(token: str, word: str) -> int | None:
    """Число опечаток между словом запроса и словом карточки; None, если слова не похожи."""
    if token in word:
        return 0
    if len(token) < SHORTEST_FUZZY or not token.isalpha():
        return None
    limit = 2 if len(token) >= TWO_ERRORS_FROM else 1
    # Начало длинного слова тоже подходит: «шурупв» для «шуруповёрт».
    best = min(distance(token, part, limit) for part in {word, word[: len(token)]})
    return best if best <= limit else None


def similar(query: str, texts: Iterable[tuple[str, str]]) -> list[str]:
    """Ключи карточек, где каждое слово запроса нашлось с допустимым числом опечаток; ближайшие первыми."""
    tokens = query.split()
    # Слова в каталоге повторяются, каждое сравнивается один раз.
    compared: dict[tuple[str, str], int | None] = {}

    def nearest(token: str, words: list[str]) -> int | None:
        for word in words:
            if (token, word) not in compared:
                compared[token, word] = _word_errors(token, word)
        return min((e for w in words if (e := compared[token, w]) is not None), default=None)

    found = []
    for key, text in texts:
        words = text.split()
        errors = [nearest(token, words) for token in tokens]
        if tokens and None not in errors:
            found.append((sum(e for e in errors if e), key))
    return [key for _, key in sorted(found, key=lambda f: f[0])]
