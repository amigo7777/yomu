"""Inspect available dictionary glosses with real local data, without translation."""
import argparse
from dataclasses import asdict
import json

from app.db import SessionLocal
from app.kb.candidates import DictionaryCandidateGenerator
from app.nlp import SUPPORTED, analyze


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang", choices=SUPPORTED, default="ja")
    parser.add_argument("--text", required=True)
    parser.add_argument("--lemma", help="Only print tokens with this lemma")
    args = parser.parse_args()
    with SessionLocal() as db:
        generator = DictionaryCandidateGenerator(db)
        for token in analyze(args.lang, args.text):
            if token.get("t") != "w" or (args.lemma and token.get("l") != args.lemma):
                continue
            candidates = generator.generate(args.lang, token)
            print(json.dumps({
                "token": token,
                "candidate_count": len(candidates),
                "candidates": [asdict(candidate) for candidate in candidates],
            }, ensure_ascii=False))


if __name__ == "__main__":
    main()
