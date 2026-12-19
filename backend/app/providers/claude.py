import json
import re

from anthropic import Anthropic

from ..config import settings

_LANG = {"ja": "японский", "ko": "корейский"}


def _extract_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b < 0:
        raise ValueError("Модель вернула ответ не в формате JSON")
    return json.loads(text[a : b + 1])


class ClaudeProvider:
    name = "claude"

    def __init__(self) -> None:
        if not settings.anthropic_api_key:
            raise RuntimeError("Не задан ANTHROPIC_API_KEY")
        self.client = Anthropic(api_key=settings.anthropic_api_key)

    def _ask(self, system: str, user: str, max_tokens: int = 1500) -> str:
        r = self.client.messages.create(
            model=settings.anthropic_model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return "".join(b.text for b in r.content if b.type == "text").strip()

    def translate(self, text: str, lang: str, *, target_lang: str = "ru") -> str:
        if target_lang != "ru" or lang not in _LANG:
            raise ValueError("Claude provider supports only Japanese/Korean to Russian translation")
        system = (
            f"Ты переводчик с языка «{_LANG[lang]}» на русский для читателей художественных книг. "
            "Переводи точно и естественно, сохраняя тон. Верни только перевод, без комментариев."
        )
        return self._ask(system, text)

    def translate_word(self, word: str, lang: str, context: str | None = None) -> str:
        if lang not in _LANG:
            raise ValueError("Unsupported Claude source language")
        system = (
            f"Ты словарь «{_LANG[lang]} → русский» для начинающих. Дай 1–3 коротких русских значения слова "
            "через запятую, с учётом контекста. Только значения, без пояснений."
        )
        user = f"Слово: {word}" + (f"\nКонтекст: {context}" if context else "")
        return self._ask(system, user, 200)

    def explain(self, text: str, lang: str, words: list[dict]) -> dict:
        if lang not in _LANG:
            raise ValueError("Unsupported Claude source language")
        system = (
            f"Ты преподаватель языка «{_LANG[lang]}» для русскоязычных новичков. "
            "Объясняй просто и по-русски. Отвечай ТОЛЬКО JSON без markdown и текста вокруг, схема:\n"
            '{"translation": "перевод на русский", '
            '"level": "оценка сложности: JLPT N5–N1 для японского или TOPIK 1–6 для корейского", '
            '"notes": [{"pattern": "грамматическая конструкция или форма", "explanation": "понятное объяснение"}], '
            '"tip": "одно короткое пояснение по смыслу или нюансу, если нужно, иначе пустая строка"}'
        )
        hint = "; ".join(f"{w['surface']} ({w['lemma']}: {w['pos']})" for w in words[:40])
        user = f"Предложение:\n{text}\n\nПредварительный разбор слов: {hint}"
        return _extract_json(self._ask(system, user, 1800))
