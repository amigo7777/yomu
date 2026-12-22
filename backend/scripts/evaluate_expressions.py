"""Offline smoke corpus for the stage-7.5 expression recognizer (no database or MT)."""
import argparse
from dataclasses import asdict, dataclass
import json

from app import nlp
from app.nlp.expressions import ENTRIES, recognize


@dataclass(frozen=True)
class Case:
    lang: str
    text: str
    expected: tuple[str, ...]


# One original inflected example per entry, plus boundary/negative probes.
CASES = (
    Case("ja", "気を付けてください。", ("ja-careful",)),
    Case("ja", "足を洗った。", ("ja-wash-feet",)),
    Case("ja", "腹が立った。", ("ja-angry",)),
    Case("ja", "手を貸した。", ("ja-help",)),
    Case("ja", "目を通した。", ("ja-skim",)),
    Case("ja", "耳を傾けた。", ("ja-listen",)),
    Case("ko", "발이 넓었다.", ("ko-many-friends",)),
    Case("ko", "눈이 높았다.", ("ko-high-standards",)),
    Case("ko", "입이 무겁다.", ("ko-keep-secret",)),
    Case("ko", "손이 컸다.", ("ko-generous",)),
    Case("ko", "마음을 먹었다.", ("ko-decide",)),
    Case("ko", "귀를 기울였다.", ("ko-listen",)),
    Case("en", "He gave it up.", ("en-give-up",)),
    Case("en", "She broke the ice.", ("en-break-ice",)),
    Case("en", "They took care of him.", ("en-take-care",)),
    Case("en", "She looked after the children.", ("en-look-after",)),
    Case("en", "Pay attention to this.", ("en-attention",)),
    Case("en", "We ran out of milk.", ("en-run-out",)),
    Case("en", "I am under the weather.", ("en-unwell",)),
    Case("ru", "Он работал спустя рукава.", ("ru-careless",)),
    Case("ru", "Он держал язык за зубами.", ("ru-keep-quiet",)),
    Case("ru", "Они били баклуши.", ("ru-idle",)),
    Case("ru", "Он водил меня за нос.", ("ru-mislead",)),
    Case("ru", "Не вешай нос.", ("ru-discouraged",)),
    Case("ru", "Она взяла себя в руки.", ("ru-composure",)),
    Case("ja", "気がついた。", ()),
    Case("ja", "手を。貸した。", ()),
    Case("ko", "발은 넓었다.", ()),
    Case("ko", "마음을, 먹었다.", ()),
    Case("en", "He gave. Up we went.", ()),
    Case("en", "They broke a piece of ice.", ()),
    Case("en", "Give\nup.", ()),
    Case("ru", "Он держал язык за щекой.", ()),
    Case("ru", "Спустя два дня рукава высохли.", ()),
    Case("en", "🐈 He gave up. She gave up.", ("en-give-up", "en-give-up")),
)


def evaluate(case: Case, target: str) -> dict:
    tokens = nlp.analyze(case.lang, case.text)
    matches = recognize(case.lang, case.text, tokens, target)
    actual = tuple(m.id for m in matches)
    offsets_exact = all(case.text[m.start:m.end] == m.surface for m in matches)
    return {"lang": case.lang, "target_lang": target, "text": case.text,
            "expected": case.expected, "actual": actual, "offsets_exact": offsets_exact,
            "matches": [asdict(m) for m in matches], "passed": actual == case.expected and offsets_exact}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang", choices=("ja", "ko", "en", "ru"))
    parser.add_argument("--target-lang", choices=("ja", "ko", "en", "ru"),
                        help="Default: en for Russian sources, ru for all others")
    args = parser.parse_args()
    from app.providers.languages import default_target, SUPPORTED_TRANSLATION_PAIRS
    cases = [c for c in CASES if (args.lang is None or c.lang == args.lang)
             and (args.target_lang is None or (c.lang, args.target_lang) in SUPPORTED_TRANSLATION_PAIRS)]
    if not cases:
        parser.error("No cases for this language pair")
    rows = []
    for case in cases:
        row = evaluate(case, args.target_lang or default_target(case.lang))
        print(json.dumps(row, ensure_ascii=False))
        rows.append(row)
    passed = sum(r["passed"] for r in rows)
    print(json.dumps({"cases": len(rows), "exact_case_matches": passed,
                      "catalog_entries": len(ENTRIES), "scope": "pattern_smoke_tests_not_semantic_accuracy"}))
    if passed != len(rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
