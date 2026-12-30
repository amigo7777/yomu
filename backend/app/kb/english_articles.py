"""Small curated grammar entries, independent of MT, database seeding and cache."""


def article(surface: str | None, lemma: str | None, pos: str) -> dict | None:
    if pos != "DET" or not isinstance(surface, str) or (lemma is not None and not isinstance(lemma, str)):
        return None
    form = (surface or "").casefold()
    base = (lemma or surface or "").casefold()
    if form in ("a", "an") and base in ("a", "an"):
        return {
            "reference_id": "article:a",
            "title": f"{form} — неопределённый артикль",
            "explanation": "Употребляется перед исчисляемым существительным в единственном числе, когда речь идёт об одном из предметов, а не об уже определённом предмете. A ставится перед согласным звуком, an — перед гласным звуком. Обычно отдельно не переводится.",
            "examples": [{"src": "I bought a book.", "ru": "Я купил книгу."},
                         {"src": "She ate an apple.", "ru": "Она съела яблоко."},
                         {"src": "an hour / a university", "ru": "час / университет (выбор зависит от звука, не буквы)"}],
            "kind": "article", "level": None,
        }
    if form == "the" and base == "the":
        return {
            "reference_id": "article:the",
            "title": "the — определённый артикль",
            "explanation": "Указывает на конкретный предмет или предметы, которые можно определить из ситуации или предыдущего текста. Употребляется с существительными в единственном и множественном числе, а также с неисчисляемыми существительными. Обычно отдельно не переводится.",
            "examples": [{"src": "The book is interesting.", "ru": "Книга интересная."},
                         {"src": "Close the door.", "ru": "Закрой дверь."}],
            "kind": "article", "level": None,
        }
    return None
