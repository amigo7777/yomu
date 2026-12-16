"""Evaluate semantic ranking using cached local embeddings; no MT or downloads."""
import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import time

from app.config import settings
from app.nlp import SUPPORTED, analyze
from app.nlp.alignment.labse import LabseEmbeddingProvider
from app.nlp.dictionary_candidates import LexicalRecord, build_candidates
from app.nlp.wsd import build_context, word_occurrences
from app.nlp.wsd.semantic import SemanticRanker, SemanticRankingProfile


_HAND = ("forepaw; foreleg", "hand; arm", "hand; worker; help", "handle",
         "means; way; trick; move; technique; workmanship", "trouble; care; effort")
_MOUTH = ("mouth; lips", "opening; entrance; hole", "speech; words")
_FOOT = ("foot; leg", "means of transport", "pace; gait")


@dataclass(frozen=True)
class Case:
    name: str
    source: str
    target: str
    target_lang: str
    lemma: str
    reading: str
    glosses: tuple[str, ...]
    expected: str


# The six 手 groups are reproduced from the user's real JMdict output.
# Other groups are explicitly hand-written fixtures, not a JMdict dataset.
CASES = (
    Case("hand-ru", "手を上げた。", "Он поднял руку.", "ru", "手", "て", _HAND, _HAND[1]),
    Case("method-ru", "問題を解決する手がある。", "Есть способ решить проблему.", "ru", "手", "て", _HAND, _HAND[4]),
    Case("hand-en-overlap", "手を上げた。", "Raise your hand.", "en", "手", "て", _HAND, _HAND[1]),
    Case("method-en", "問題を解決する手がある。", "There is a way to solve the problem.", "en",
         "手", "て", _HAND, _HAND[4]),
    Case("mouth-ru", "口を開けた。", "Он открыл рот.", "ru", "口", "くち", _MOUTH, _MOUTH[0]),
    Case("opening-ru", "袋の口を閉じた。", "Он закрыл отверстие мешка.", "ru", "口", "くち", _MOUTH, _MOUTH[1]),
    Case("foot-ru", "足が痛い。", "У меня болит нога.", "ru", "足", "あし", _FOOT, _FOOT[0]),
    Case("transport-ru", "駅までの足がない。", "Нет транспорта, чтобы доехать до станции.", "ru",
         "足", "あし", _FOOT, _FOOT[1]),
)


def evaluate_case(case: Case, ranker: SemanticRanker) -> dict:
    occurrences = word_occurrences(case.source, analyze("ja", case.source))
    index = next(i for i, o in enumerate(occurrences) if o.token.get("l") == case.lemma)
    context = build_context(case.source, "ja", occurrences, index,
                            translation=case.target, target_lang=case.target_lang)
    candidates = build_candidates("ja", context.occurrence.token, [
        LexicalRecord("dictionary", 1, case.lemma, case.reading, {"en": list(case.glosses)}),
    ])
    result = ranker.rank(context, candidates)
    eligible = [r for r in result.ranked if r.eligible]
    # A stable sort alone must not count tied raw scores as a correct top-1.
    expected_rank = next((i+1 for i, r in enumerate(eligible) if r.gloss == case.expected), None)
    if expected_rank is not None:
        # Count a tied expected score pessimistically: the last tied position.
        expected_score = eligible[expected_rank-1].score
        expected_rank = max(i+1 for i, r in enumerate(eligible) if abs(r.score-expected_score) <= 1e-12)
    suggested = (candidates[result.suggested_index].gloss if result.suggested_index is not None else None)
    return {
        "case": case.name, "source": case.source, "target": case.target, "target_lang": case.target_lang,
        "expected": case.expected, "expected_rank": expected_rank, "status": result.status,
        "reason": result.reason, "top": eligible[0].gloss if eligible else None,
        "suggested": suggested, "margin": result.margin,
        "lexical_status": result.lexical.status, "lexical_reason": result.lexical.reason,
        "ranked": [asdict(r) for r in result.ranked],
    }


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    correct = sum(row["expected_rank"] == 1 for row in rows)
    suggested = [row for row in rows if row["suggested"] is not None]
    accepted_correct = sum(row["suggested"] == row["expected"] for row in suggested)
    return {
        "cases": n,
        "ranked_cases": sum(row["expected_rank"] is not None for row in rows),
        "top1_correct": correct,
        "top1_accuracy": correct/n if n else None,
        "mean_reciprocal_rank": sum(1/row["expected_rank"] if row["expected_rank"] else 0 for row in rows)/n if n else None,
        "suggestions": len(suggested),
        "correct_suggestions": accepted_correct,
        "suggestion_coverage": len(suggested)/n if n else None,
        "suggestion_precision": accepted_correct/len(suggested) if suggested else None,
        "embedding_failures": sum(row["reason"] == "embedding_unavailable" for row in rows),
    }


def _benchmark(ranker: SemanticRanker) -> bool:
    rows = []
    for case in CASES:
        row = evaluate_case(case, ranker)
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False))
        if row["reason"] == "embedding_unavailable":
            # Loading failure is an execution error, not evidence about accuracy.
            break
    summary = summarize(rows)
    summary["planned_cases"] = len(CASES)
    print(json.dumps({"benchmark": summary}, ensure_ascii=False))
    return len(rows) == len(CASES) and not summary["embedding_failures"]


def _database(args, ranker: SemanticRanker, parser) -> bool:
    from app.db import SessionLocal
    from app.kb.candidates import DictionaryCandidateGenerator

    alignment = None
    translation = args.translation
    if args.alignment_file:
        if translation is not None:
            parser.error("Use --translation or --alignment-file, not both")
        payload = json.loads(args.alignment_file.read_text(encoding="utf-8-sig"))
        if not isinstance(payload, dict) or not isinstance(payload.get("alignment"), dict):
            parser.error("Response must contain a non-null alignment object")
        translation, alignment = payload.get("translation"), payload["alignment"]
        if not isinstance(translation, str):
            parser.error("Response must contain translation text")
    if not args.lemma:
        parser.error("--lemma is required for database evaluation (avoid encoding every word)")
    occurrences = word_occurrences(args.text, analyze(args.lang, args.text))
    found = False
    with SessionLocal() as db:
        generator = DictionaryCandidateGenerator(db)
        for i, occurrence in enumerate(occurrences):
            if occurrence.token.get("l") != args.lemma:
                continue
            found = True
            context = build_context(args.text, args.lang, occurrences, i,
                                    translation=translation, target_lang=args.target_lang, alignment=alignment)
            result = ranker.rank(context, generator.generate(args.lang, occurrence.token))
            print(json.dumps(asdict(result), ensure_ascii=False))
            if result.reason == "embedding_unavailable":
                return False
    if not found:
        parser.error("No analyzed word with the specified lemma")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--benchmark", action="store_true", help="Run the eight labeled fixture cases without a DB")
    mode.add_argument("--text", help="Exact source text")
    parser.add_argument("--lang", choices=SUPPORTED, default="ja")
    parser.add_argument("--target-lang", choices=("ru", "en"), default="ru")
    parser.add_argument("--translation", help="Existing translation of a single source sentence")
    parser.add_argument("--alignment-file", type=Path, help="Saved /translate response JSON")
    parser.add_argument("--lemma", help="Required for database evaluation")
    parser.add_argument("--model", default=settings.translation_alignment_model)
    parser.add_argument("--batch-size", type=int, default=settings.translation_alignment_batch_size)
    defaults = SemanticRankingProfile()
    parser.add_argument("--target-weight", type=float, default=defaults.target_weight)
    parser.add_argument("--group-weight", type=float, default=defaults.group_weight)
    parser.add_argument("--lexical-weight", type=float, default=defaults.lexical_weight)
    parser.add_argument("--min-similarity", type=float, default=defaults.min_similarity)
    parser.add_argument("--min-margin", type=float, default=defaults.min_margin)
    parser.add_argument("--max-texts", type=int, default=defaults.max_texts)
    args = parser.parse_args()
    if args.benchmark and any((args.translation is not None, args.alignment_file, args.lemma)):
        parser.error("Benchmark uses its own text, translation and lemma")
    try:
        profile = SemanticRankingProfile(target_weight=args.target_weight, group_weight=args.group_weight,
            lexical_weight=args.lexical_weight, min_similarity=args.min_similarity,
            min_margin=args.min_margin, max_texts=args.max_texts)
        provider = LabseEmbeddingProvider(args.model, batch_size=args.batch_size, local_files_only=True)
    except ValueError as exc:
        parser.error(str(exc))
    ranker = SemanticRanker(provider, profile)
    start = time.perf_counter()
    print(json.dumps({"model": args.model, "local_files_only": True, "profile": asdict(profile)}))
    success = _benchmark(ranker) if args.benchmark else _database(args, ranker, parser)
    print(json.dumps({"elapsed_seconds_including_load": time.perf_counter()-start}))
    if not success:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
