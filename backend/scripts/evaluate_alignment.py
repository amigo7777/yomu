"""Manual local smoke evaluation; run python -m scripts.evaluate_alignment."""
import argparse
import json
import math
import time
from dataclasses import asdict
from app.nlp.alignment import TranslationAligner, AlignmentProfile
from app.nlp.alignment.labse import LabseEmbeddingProvider
from app.providers.result import SourceSpan, assemble


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="sentence-transformers/LaBSE")
    parser.add_argument("--local-files-only", action="store_true")
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--target-lang", choices=("ru", "en"), default="ru",
                        help="Use manually labeled Japanese-Russian or Japanese-English examples")
    args = parser.parse_args()
    provider = LabseEmbeddingProvider(args.model, batch_size=args.batch_size,
                                      local_files_only=args.local_files_only)
    aligner = TranslationAligner(provider, profile=AlignmentProfile(length_ratio=2))
    cases = [
        ("猫が眠っている。犬が走っている。", "Кошка спит. Собака бежит.", ["1:1", "1:1"]),
        ("雨が降っていた。だから家にいた。", "Я остался дома, потому что шёл дождь.", ["2:1"]),
        ("彼は立ち上がり、窓を開けた。", "Он встал. Затем открыл окно.", ["1:2"]),
    ]
    if args.target_lang == "en":
        cases = [
            ("猫が眠っている。犬が走っている。", "The cat is sleeping. The dog is running.", ["1:1", "1:1"]),
            ("雨が降っていた。だから家にいた。", "I stayed home because it was raining.", ["2:1"]),
            ("彼は立ち上がり、窓を開けた。", "He stood up. Then he opened the window.", ["1:2"]),
            ("スミス博士が到着した。彼はドアを開けた。", "Dr. Smith arrived. He opened the door.", ["1:1", "1:1"]),
            ("「待って！」彼は立ち止まった。", '“Wait!” He stopped.', ["1:1", "1:1"]),
        ]
    start = time.perf_counter()
    correct = 0
    for source, target, expected in cases:
        result = assemble(source, "ja", args.target_lang, "fixture", "fixture",
                          [(SourceSpan(source, 0, len(source)), target)])
        aligned = aligner.align(result)
        actual = [u.alignment_type for u in aligned.units]
        correct += actual == expected
        print(json.dumps({"source": source, "target": target, "expected": expected,
                          "actual": actual, "alignment": asdict(aligned)}, ensure_ascii=False))
    comparison = ["Кошка спит.", "Сегодня идёт дождь."] if args.target_lang == "ru" else [
        "The cat is sleeping.", "It is raining today."]
    vectors = provider.encode(["猫が眠っている。", *comparison])
    def cosine(a, b):
        return sum(x*y for x,y in zip(a,b))/(math.hypot(*a)*math.hypot(*b))
    print(json.dumps({"target_lang": args.target_lang,
                      "exact_case_matches": correct, "cases": len(cases),
                      "positive_cosine": cosine(vectors[0], vectors[1]),
                      "negative_cosine": cosine(vectors[0], vectors[2]),
                      "elapsed_seconds_including_load": time.perf_counter()-start}))


if __name__ == "__main__":
    main()
