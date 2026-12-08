"""Ядро обогащения словаря русскими значениями: промпты, разбор и проверка ответов модели.

Здесь нет обращений к базе данных и сети, только стандартная библиотека: модель передаётся функцией
complete(system, user, max_tokens) -> str. Поэтому логику можно проверить на подставной модели.
"""
import json
import re

PROMPT_VERSION = "v1"
CYRILLIC = re.compile(r"[А-Яа-яЁё]")
FOREIGN = re.compile(r"[A-Za-z\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")  # латиница, кана, иероглифы, хангыль
CONFIDENCE = ("high", "medium", "low")
MAX_RU_ITEMS = 4
MAX_RU_LEN = 60
MAX_NOTE_LEN = 120

LANG_NAME = {"ja": "японский", "ko": "корейский"}
LEVEL_SCALE = {"ja": "JLPT N5–N1", "ko": "TOPIK 1–6"}

_ANSWER_FORMAT = (
    "Ответ: ТОЛЬКО JSON-массив без markdown и пояснений, по одному объекту на каждый \"id\" из списка, "
    "в том же порядке:\n"
    '[{"id": "...", "ru": ["..."], "confidence": "high", "note": ""}]'
)

_WORD_SYSTEM = """Ты составляешь учебный словарь «{lang} → русский» для русскоязычных новичков (уровни {scale}).
Для каждого слова из списка дай русские значения.

Правила:
1. Опирайся только на присланные английские значения. Не добавляй значений, которых в них нет, и не выдумывай чтения.
2. Дай от 1 до 4 коротких русских значений (слово или короткая фраза, до 40 знаков), от самого частого к более редкому. Существительные в именительном падеже единственного числа, глаголы в инфинитиве, прилагательные в мужском роде.
3. Если у слова несколько чтений с разными значениями, укажи чтение в скобках: «жизнь (せい)», «сырой (なま)».
4. Если это имя собственное, топоним, частица, суффикс или чисто грамматическая единица, оставь "ru": [] и в "note" кратко объясни почему.
5. "confidence": "high" — значения однозначны; "medium" — есть сомнения в подборе слов или нюансов; "low" — английские значения неясны, противоречивы или их слишком мало.
6. "note": пустая строка или очень короткая пометка по-русски (разговорное, книжное, устаревшее, жаргон, чаще пишется каной, область употребления), не больше 80 знаков.
7. Не используй латиницу и транскрипцию в значениях.

""" + _ANSWER_FORMAT

_KANJI_SYSTEM = """Ты составляешь словарь иероглифов (кандзи) для русскоязычных новичков.
Для каждого иероглифа из списка дай русские значения.

Правила:
1. Опирайся на присланные английские значения KANJIDIC и не добавляй лишнего.
2. Дай от 1 до 4 коротких русских значений (слово или короткая фраза, до 30 знаков), от основного к дополнительным. Существительные в именительном падеже единственного числа, глаголы в инфинитиве.
3. Чтения не переводи и не пересказывай.
4. "confidence": "high" — значение однозначно; "medium" — есть сомнения; "low" — английские значения неясны.
5. "note": пустая строка или очень короткая пометка по-русски (например, «в основном в составе слов»), не больше 80 знаков.
6. Не используй латиницу и транскрипцию в значениях.

""" + _ANSWER_FORMAT


def _payload(kind: str, item: dict) -> dict:
    if kind == "kanji":
        return {
            "id": item["id"], "kanji": item["key"], "en": item.get("en", [])[:10],
            "on": item.get("on", [])[:4], "kun": item.get("kun", [])[:4], "strokes": item.get("strokes"),
        }
    entries = [
        {"reading": e.get("reading"), "en": (e.get("en") or [])[:12]} for e in (item.get("entries") or [])[:3]
    ]
    out = {"id": item["id"], "word": item["key"], "entries": entries}
    if item.get("level"):
        out["level"] = item["level"]
    return out


def build_prompt(kind: str, lang: str, items: list[dict]) -> tuple[str, str]:
    template = _KANJI_SYSTEM if kind == "kanji" else _WORD_SYSTEM
    system = template.replace("{lang}", LANG_NAME.get(lang, lang)).replace("{scale}", LEVEL_SCALE.get(lang, ""))
    user = json.dumps([_payload(kind, it) for it in items], ensure_ascii=False, separators=(",", ":"))
    return system, "Список:\n" + user


def extract_json(text: str):
    t = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    a, b = t.find("["), t.rfind("]")
    if a < 0 or b <= a:
        raise ValueError("в ответе нет JSON-массива")
    try:
        return json.loads(t[a : b + 1])
    except json.JSONDecodeError as e:
        raise ValueError(f"некорректный JSON: {e.msg}") from e


def validate_entry(raw: dict) -> dict:
    ru_raw = raw.get("ru")
    if not isinstance(ru_raw, list):
        raise ValueError('поле "ru" не список')
    ru: list[str] = []
    for item in ru_raw:
        if not isinstance(item, str):
            raise ValueError('в "ru" не строка')
        for v in re.split(r"[;|]", item):  # модель иногда склеивает несколько значений в одну строку
            v = v.strip().strip("«»\"'").strip()
            if v and v.lower() not in (x.lower() for x in ru):
                ru.append(v)
    ru = ru[:MAX_RU_ITEMS]
    for v in ru:
        if len(v) > MAX_RU_LEN:
            raise ValueError(f"слишком длинное значение: {v[:20]}…")
        if not CYRILLIC.search(v):
            raise ValueError(f"значение без кириллицы: {v}")
        if FOREIGN.search(v):
            raise ValueError(f"в значении латиница или иероглифы: {v}")
    conf = raw.get("confidence")
    note = raw.get("note")
    return {
        "ru": ru,
        "confidence": conf if conf in CONFIDENCE else "medium",
        "note": note.strip()[:MAX_NOTE_LEN] if isinstance(note, str) and not FOREIGN.search(note) else "",
    }


def parse_response(text: str, ids: list[str]) -> tuple[dict[str, dict], dict[str, str]]:
    """Возвращает (удачные по id, ошибки по id). Лишние и повторные id игнорируются."""
    try:
        data = extract_json(text)
    except ValueError as e:
        return {}, {i: str(e) for i in ids}
    if not isinstance(data, list):
        return {}, {i: "ответ не массив" for i in ids}
    wanted = set(ids)
    ok: dict[str, dict] = {}
    failed: dict[str, str] = {}
    for raw in data:
        if not isinstance(raw, dict):
            continue
        rid = str(raw.get("id", ""))
        if rid not in wanted or rid in ok or rid in failed:
            continue
        try:
            ok[rid] = validate_entry(raw)
        except ValueError as e:
            failed[rid] = str(e)
    for i in ids:
        if i not in ok and i not in failed:
            failed[i] = "нет в ответе"
    return ok, failed


def enrich_batch(complete, kind: str, lang: str, items: list[dict], retry_single: bool = True):
    """Обогащает пачку. Неудачные слова повторяет по одному (один раз). Ошибки сети и API не перехватывает."""
    ids = [it["id"] for it in items]
    system, user = build_prompt(kind, lang, items)
    text = complete(system, user, min(8000, 300 + 170 * len(items)))
    ok, failed = parse_response(text, ids)
    if retry_single and failed and len(items) > 1:
        by_id = {it["id"]: it for it in items}
        for i in list(failed):
            s, u = build_prompt(kind, lang, [by_id[i]])
            o, f = parse_response(complete(s, u, 600), [i])
            if i in o:
                ok[i] = o[i]
                failed.pop(i)
            else:
                failed[i] = f.get(i, failed[i])
    return ok, failed


def batches(items: list, size: int):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def estimate(kind: str, lang: str, items: list[dict], batch_size: int) -> dict:
    """Грубая оценка числа токенов (по числу знаков). Стоимость считайте по тарифу своей модели."""
    n_in = n_out = n_batches = 0
    for chunk in batches(items, batch_size):
        system, user = build_prompt(kind, lang, chunk)
        n_in += (len(system) + len(user)) * 10 // 22
        n_out += 50 * len(chunk)
        n_batches += 1
    return {"items": len(items), "batches": n_batches, "input_tokens": n_in, "output_tokens": n_out}


# ---------- проверка человеком ----------

REVIEW_COLUMNS = [
    "id", "kind", "lang", "key", "reading", "level", "english", "ru", "confidence", "note", "verdict", "corrected_ru",
]
_OK = {"ok", "ок", "+", "да", "y", "yes", "1", "верно", "правильно"}
_BAD = {"bad", "-", "нет", "n", "no", "0", "неверно", "плохо", "неправильно"}


def parse_verdict(verdict: str, corrected: str):
    """('ok'|'bad'|'fix'|'unknown'|None, список значений для 'fix')."""
    corrected = (corrected or "").strip()
    if corrected:
        parts = [p.strip() for p in re.split(r"[|;]", corrected) if p.strip()]
        return "fix", parts
    v = (verdict or "").strip().lower()
    if not v:
        return None, None
    if v in _OK:
        return "ok", None
    if v in _BAD:
        return "bad", None
    return "unknown", None
