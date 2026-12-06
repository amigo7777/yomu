"""Транслитерация японской каны кириллицей по системе Поливанова (для имён и неизвестных слов).

Долгота гласных не передаётся (Токё, Осака, Юки), «н» перед б/п/м пишется как «м» (Симбун).
"""

_ROWS = {
    "あ": "а", "い": "и", "う": "у", "え": "э", "お": "о",
    "か": "ка", "き": "ки", "く": "ку", "け": "кэ", "こ": "ко",
    "さ": "са", "し": "си", "す": "су", "せ": "сэ", "そ": "со",
    "た": "та", "ち": "ти", "つ": "цу", "て": "тэ", "と": "то",
    "な": "на", "に": "ни", "ぬ": "ну", "ね": "нэ", "の": "но",
    "は": "ха", "ひ": "хи", "ふ": "фу", "へ": "хэ", "ほ": "хо",
    "ま": "ма", "み": "ми", "む": "му", "め": "мэ", "も": "мо",
    "や": "я", "ゆ": "ю", "よ": "ё",
    "ら": "ра", "り": "ри", "る": "ру", "れ": "рэ", "ろ": "ро",
    "わ": "ва", "を": "о", "ゐ": "и", "ゑ": "э",
    "が": "га", "ぎ": "ги", "ぐ": "гу", "げ": "гэ", "ご": "го",
    "ざ": "дза", "じ": "дзи", "ず": "дзу", "ぜ": "дзэ", "ぞ": "дзо",
    "だ": "да", "ぢ": "дзи", "づ": "дзу", "で": "дэ", "ど": "до",
    "ば": "ба", "び": "би", "ぶ": "бу", "べ": "бэ", "ぼ": "бо",
    "ぱ": "па", "ぴ": "пи", "ぷ": "пу", "ぺ": "пэ", "ぽ": "по",
    "ゔ": "ву",
}
_SMALL_Y = {"ゃ": "я", "ゅ": "ю", "ょ": "ё"}
_Y_BASE = {
    "き": "к", "し": "с", "ち": "т", "に": "н", "ひ": "х", "み": "м", "り": "р",
    "ぎ": "г", "じ": "дз", "ぢ": "дз", "び": "б", "ぴ": "п",
}
_FOREIGN = {
    "ふぁ": "фа", "ふぃ": "фи", "ふぇ": "фэ", "ふぉ": "фо", "てぃ": "ти", "でぃ": "ди",
    "しぇ": "сэ", "ちぇ": "тэ", "じぇ": "дзэ", "うぃ": "ви", "うぇ": "вэ", "うぉ": "во",
}
_VOWELS = "аиуэоёюя"
_SIMPLE = {"ё": "о", "ю": "у", "я": "а"}


def to_hiragana(text: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "\u30a1" <= c <= "\u30f6" else c for c in text)


def _syllables(h: str) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(h):
        c = h[i]
        nxt = h[i + 1] if i + 1 < len(h) else ""
        if c + nxt in _FOREIGN:
            out.append(_FOREIGN[c + nxt])
            i += 2
            continue
        if nxt in _SMALL_Y and c in _Y_BASE:
            out.append(_Y_BASE[c] + _SMALL_Y[nxt])
            i += 2
            continue
        if c == "っ":
            out.append("Q")
        elif c == "ん":
            out.append("N")
        elif c == "ー":
            out.append("L")
        elif c in _ROWS:
            out.append(_ROWS[c])
        elif c in _SMALL_Y:
            out.append(_SMALL_Y[c])
        elif c in " ・　":
            out.append(" ")
        else:
            out.append(c)
        i += 1
    return out


def _assemble(syls: list[str]) -> str:
    res: list[str] = []
    last_v = ""
    pending_q = False
    for idx, s in enumerate(syls):
        if s == "L":
            continue
        if s == "Q":
            pending_q = True
            continue
        if s == "N":
            nxt = next((t for t in syls[idx + 1:] if t not in ("L", "Q", "N")), "")
            res.append("м" if nxt[:1] in ("б", "п", "м") and nxt else "н")
            last_v = ""
            continue
        if s == " ":
            res.append(" ")
            last_v = ""
            continue
        if pending_q:
            pending_q = False
            if s[:1] and s[0] not in _VOWELS and s[0].isalpha():
                s = ("т" if s[0] == "ц" else s[0]) + s
        if s in ("а", "и", "у", "э", "о") and last_v:
            prev = _SIMPLE.get(last_v, last_v)
            if s == prev or (s == "у" and prev == "о"):
                continue  # долгий гласный не удваиваем
            if s == "и" and prev == "э":
                res.append("й")
                last_v = ""
                continue
        res.append(s)
        last_v = s[-1] if s and s[-1] in _VOWELS else ""
    return "".join(res)


def to_cyrillic(reading: str, capitalize: bool = True) -> str:
    text = _assemble(_syllables(to_hiragana(reading)))
    return " ".join(w.capitalize() for w in text.split(" ")) if capitalize else text
