"""Read-only WSD diagnostics using an existing translation, never a translation model."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

from app.db import SessionLocal
from app.kb.candidates import DictionaryCandidateGenerator
from app.nlp import SUPPORTED, analyze
from app.nlp.wsd import WordSenseDisambiguator, build_context, word_occurrences


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang", choices=SUPPORTED, default="ja")
    parser.add_argument("--text", required=True, help="Exact source text (as sent to translation)")
    parser.add_argument("--target-lang", default="ru", choices=("ru", "en"))
    parser.add_argument("--translation", help="Existing translation of one sentence")
    parser.add_argument("--alignment-file", type=Path,
                        help="Saved /translate response JSON with translation and alignment")
    parser.add_argument("--lemma", help="Filter by lemma")
    args = parser.parse_args()
    alignment = None
    translation = args.translation
    if args.alignment_file:
        if translation is not None:
            parser.error("Use --translation or --alignment-file, not both")
        payload = json.loads(args.alignment_file.read_text(encoding="utf-8-sig"))
        if not isinstance(payload, dict) or not isinstance(payload.get("alignment"), dict):
            parser.error("The response must contain a non-null alignment object")
        translation, alignment = payload.get("translation"), payload["alignment"]
        if not isinstance(translation, str):
            parser.error("The response must contain translation text")
    occurrences = word_occurrences(args.text, analyze(args.lang, args.text))
    with SessionLocal() as db:
        generator = DictionaryCandidateGenerator(db)
        resolver = WordSenseDisambiguator()
        for i, occurrence in enumerate(occurrences):
            if args.lemma and occurrence.token.get("l") != args.lemma:
                continue
            context = build_context(args.text, args.lang, occurrences, i,
                                    translation=translation, target_lang=args.target_lang,
                                    alignment=alignment)
            candidates = generator.generate(args.lang, occurrence.token)
            print(json.dumps(asdict(resolver.resolve(context, candidates)), ensure_ascii=False))


if __name__ == "__main__":
    main()
