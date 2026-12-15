"""Kana reading and Hepburn-style romanization, preserving ASCII vowel spelling."""
import unicodedata

import pykakasi

_kks = pykakasi.kakasi()
_PARTICLES = {"は": "わ", "へ": "え", "を": "お"}


def to_hiragana(text: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c
                   for c in unicodedata.normalize("NFKC", text))


def reading(surface: str, dictionary_reading: str | None = None) -> str:
    if dictionary_reading and dictionary_reading != "*":
        return to_hiragana(dictionary_reading)
    return "".join(item["hira"] for item in _kks.convert(surface))


def romanize(morphs: list[dict]) -> tuple[str, str]:
    """Convert the complete phonetic sequence, not isolated morphemes.

    Keep the displayed kana spelling of particles but use their pronunciation.
    ASCII long vowels (e.g. toukyou) retain the existing API convention.
    """
    kana = []
    phonetic = []
    for m in morphs:
        h = reading(m["f"], m.get("reading"))
        if m["pos"] == "助詞" and m["f"] in _PARTICLES:
            kana.append(m["f"])
            phonetic.append(_PARTICLES[m["f"]])
        else:
            kana.append(h)
            phonetic.append(h)
    # Convert kana runs together so sokuon can see the next consonant.
    roma = "".join(item["hepburn"] for item in _kks.convert("".join(phonetic)))
    return "".join(kana), roma
