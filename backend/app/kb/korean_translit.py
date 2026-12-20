"""Conservative Hangul-to-Cyrillic rendering for names.

This is an approximate reading aid, not a complete phonological implementation
of Korean practical transcription. Established Russian spellings take priority.
"""
import re
import unicodedata

# Exact, established spellings (including the Japanese names in Korean text).
_ESTABLISHED = {
    "서울": "Сеул",
    "부산": "Пусан",
    "라쇼몬": "Расёмон",
    "류노스케": "Рюноскэ",
    "아쿠타가와": "Акутагава",
}
_HANGUL_NAME = re.compile(r"[가-힣]+(?:[ -][가-힣]+)*")

_INITIAL = ("к", "кк", "н", "т", "тт", "р", "м", "п", "пп", "с", "сс", "", "ч", "чч", "чх", "кх", "тх", "пх", "х")
_VOWEL = ("а", "э", "я", "е", "о", "э", "ё", "е", "о", "ва", "вэ", "ве", "ё", "у", "во", "ве", "ви", "ю", "ы", "ый", "и")
# Korean final obstruents are neutralized; compound finals receive an
# approximate word-final rendering rather than a made-up full pronunciation.
_FINAL = ("", "к", "к", "к", "н", "н", "н", "т", "ль", "к", "м", "ль", "ль", "ль", "п", "ль",
          "м", "п", "п", "т", "т", "н", "т", "т", "к", "т", "п", "т")
_VOICED = {0: "г", 3: "д", 7: "б", 12: "дж"}
_SONORANTS = {0, 4, 5, 6, 8, 10, 16, 21}


def _syllable(ch: str) -> tuple[int, int, int]:
    initial, rest = divmod(ord(ch) - 0xAC00, 588)
    vowel, final = divmod(rest, 28)
    return initial, vowel, final


def _word(text: str) -> str:
    syllables = [_syllable(c) for c in text]
    result = []
    previous_final = None
    for i, (initial, vowel, final) in enumerate(syllables):
        onset = _INITIAL[initial]
        if i and previous_final in _SONORANTS:
            onset = _VOICED.get(initial, onset)
        if initial == 5 and previous_final in (4, 8):
            onset = "л"
        # Independent y-vowels have a leading й in some environments.
        nucleus = _VOWEL[vowel]
        if initial == 11 and vowel in (3, 7):
            nucleus = "йэ"
        if initial == 11 and vowel == 12:
            nucleus = "йо"
        # Common open-syllable liaison for single consonants.
        coda = _FINAL[final]
        if i + 1 < len(syllables) and syllables[i + 1][0] == 11:
            coda = {1: "г", 7: "д", 17: "б", 19: "с", 22: "дж", 8: "р"}.get(final, coda)
        result.append(onset + nucleus + coda)
        previous_final = final
    return "".join(result)


def name_reading(text: str) -> tuple[str | None, bool]:
    """Return (Cyrillic, approximate); abstain for mixed/non-Hangul inputs."""
    text = unicodedata.normalize("NFC", text.strip())
    if text in _ESTABLISHED:
        return _ESTABLISHED[text], False
    if not _HANGUL_NAME.fullmatch(text):
        return None, True
    reading = "".join(_word(part).capitalize() if _HANGUL_NAME.fullmatch(part) else part
                      for part in re.split(r"([ -])", text))
    return reading, True
