"""Read-only local word/phrase alignment diagnostics; no MT or model downloads."""
import argparse
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import time

from app.config import settings
from app.nlp import SUPPORTED, analyze
from app.nlp.alignment.labse import LabseEmbeddingProvider
from app.nlp.dictionary_candidates import LexicalRecord, build_candidates
from app.nlp.wsd import build_context, word_occurrences
from app.nlp.wsd.word_alignment import WordAlignmentProfile, WordPhraseAligner, phrase_occurrences
from scripts.evaluate_semantic_ranking import CASES


@dataclass(frozen=True)
class AlignmentCase:
    name: str
    source: str
    target: str
    target_lang: str
    expected_text: str
    lemma: str | None = None
    reading: str | None = None
    glosses: tuple[str, ...] = ()
    expected_gloss: str | None = None
    phrase: str | None = None


# Eight earlier sense-ranking cases, now with manually annotated target spans,
# and two explicit source phrases. These are diagnostics, not a held-out corpus.
CASES_WITH_SPANS = tuple(
    AlignmentCase(c.name, c.source, c.target, c.target_lang, expected, c.lemma,
                  c.reading, c.glosses, c.expected)
    for c, expected in zip(CASES, ("руку", "способ", "hand", "way", "рот", "отверстие", "нога", "транспорта"))
) + (
    AlignmentCase("raise-phrase-ru", "手を上げた。", "Он поднял руку.", "ru", "поднял руку", phrase="手を上げた"),
    AlignmentCase("solve-phrase-ru", "問題を解決する手がある。", "Есть способ решить проблему.", "ru",
                  "решить проблему", phrase="問題を解決する"),
)


def _public_result(result, limit: int) -> dict:
    # Limit presentation only, never the scored competitors.
    value = asdict(replace(result, ranked_spans=result.ranked_spans[:limit]))
    value["span_count"] = len(result.ranked_spans)
    return value


def evaluate_case(case: AlignmentCase, aligner: WordPhraseAligner, limit: int = 5) -> dict:
    tokens = analyze("ja", case.source)
    if case.phrase:
        occurrences = phrase_occurrences(case.source, tokens, case.phrase)
        index = 0
    else:
        occurrences = word_occurrences(case.source, tokens)
        index = next(i for i, o in enumerate(occurrences) if o.token.get("l") == case.lemma)
    context = build_context(case.source, "ja", occurrences, index,
                            translation=case.target, target_lang=case.target_lang)
    candidates = [] if case.phrase else build_candidates("ja", context.occurrence.token, [
        LexicalRecord("dictionary", 1, case.lemma, case.reading, {"en": list(case.glosses)}),
    ])
    result = aligner.align(context, candidates)
    start = case.target.index(case.expected_text)
    expected = (start, start+len(case.expected_text))
    gold = next((r for r in result.ranked_spans if (r.span.start, r.span.end) == expected), None)
    # Pessimistic tie rank: do not treat arbitrary offset order as correctness.
    gold_rank = sum(r.score >= gold.score-1e-12 for r in result.ranked_spans) if gold else None
    top = result.ranked_spans[0].span if result.ranked_spans else None
    intersection = max(0, min(top.end, expected[1])-max(top.start, expected[0])) if top else 0
    union = (top.end-top.start)+(expected[1]-expected[0])-intersection if top else expected[1]-expected[0]
    suggested = result.suggested_span
    return {
        "case": case.name, "source": case.source, "target": case.target, "source_kind": result.source_kind,
        "source_occurrence": asdict(context.occurrence),
        "status": result.status, "reason": result.reason,
        "expected_span": {"text": case.expected_text, "start": expected[0], "end": expected[1]},
        "expected_rank": gold_rank, "top_span": asdict(top) if top else None,
        "top_exact": gold_rank == 1, "top_char_iou": intersection/union,
        "suggested_span": asdict(suggested) if suggested else None,
        "suggestion_correct": (suggested.start, suggested.end) == expected if suggested else None,
        "margin": result.margin,
        "expected_gloss": case.expected_gloss,
        "gold_span_top_gloss": gold.candidate_scores[0].gloss if gold and gold.candidate_scores else None,
        "suggested_gloss": candidates[result.suggested_candidate_index].gloss
                           if result.suggested_candidate_index is not None else None,
        "candidate_reason": result.candidate_reason,
        "span_count": len(result.ranked_spans),
        "ranked_spans": [asdict(r) for r in result.ranked_spans[:limit]],
    }


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    accepted = [r for r in rows if r["suggested_span"] is not None]
    correct = sum(r["suggestion_correct"] is True for r in accepted)
    word_cases = [r for r in rows if r["expected_gloss"] is not None]
    sense_correct = sum(r["gold_span_top_gloss"] == r["expected_gloss"] for r in word_cases)
    return {
        "cases": n, "ranked_cases": sum(r["expected_rank"] is not None for r in rows),
        "top1_exact": sum(r["top_exact"] for r in rows),
        "top1_exact_accuracy": sum(r["top_exact"] for r in rows)/n if n else None,
        "mean_top_char_iou": sum(r["top_char_iou"] for r in rows)/n if n else None,
        "suggestions": len(accepted), "correct_suggestions": correct,
        "suggestion_coverage": len(accepted)/n if n else None,
        "suggestion_precision": correct/len(accepted) if accepted else None,
        "gold_span_candidate_correct": sense_correct, "word_cases": len(word_cases),
        "embedding_failures": sum(r["reason"] == "embedding_unavailable" for r in rows),
    }


def _benchmark(aligner, limit):
    rows = []
    for case in CASES_WITH_SPANS:
        row = evaluate_case(case, aligner, limit)
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False))
        if row["reason"] == "embedding_unavailable":
            break
    metrics = summarize(rows)
    metrics["planned_cases"] = len(CASES_WITH_SPANS)
    print(json.dumps({"benchmark": metrics}, ensure_ascii=False))
    return len(rows) == len(CASES_WITH_SPANS) and not metrics["embedding_failures"]


def _diagnose(args, aligner, parser):
    translation, alignment = args.translation, None
    if args.alignment_file:
        if translation is not None:
            parser.error("Use --translation or --alignment-file, not both")
        payload = json.loads(args.alignment_file.read_text(encoding="utf-8-sig"))
        if not isinstance(payload, dict) or not isinstance(payload.get("alignment"), dict):
            parser.error("Response must contain a non-null alignment object")
        translation, alignment = payload.get("translation"), payload["alignment"]
        if not isinstance(translation, str):
            parser.error("Response must contain translation text")
    if not (args.lemma or args.phrase):
        parser.error("--lemma or --phrase is required")
    if translation is None:
        parser.error("Provide --translation or --alignment-file")
    tokens = analyze(args.lang, args.text)
    occurrences = phrase_occurrences(args.text, tokens, args.phrase) if args.phrase else word_occurrences(args.text, tokens)
    indices = [i for i, o in enumerate(occurrences)
               if (args.phrase or o.token.get("l") == args.lemma)
               and (args.source_start is None or o.start == args.source_start)]
    if not indices:
        parser.error("No occurrence matches the requested source boundaries")
    def run(i, candidates):
        context = build_context(args.text, args.lang, occurrences, i,
                                translation=translation, target_lang=args.target_lang, alignment=alignment)
        result = aligner.align(context, candidates)
        print(json.dumps(_public_result(result, args.top), ensure_ascii=False))
        return result.reason != "embedding_unavailable"
    if args.phrase:
        return all(run(i, []) for i in indices)
    from app.db import SessionLocal
    from app.kb.candidates import DictionaryCandidateGenerator
    with SessionLocal() as db:
        generator = DictionaryCandidateGenerator(db)
        return all(run(i, generator.generate(args.lang, occurrences[i].token)) for i in indices)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--benchmark", action="store_true")
    mode.add_argument("--text", help="Exact source text")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--lemma")
    selection.add_argument("--phrase", help="Exact source phrase at word/morpheme boundaries")
    parser.add_argument("--source-start", type=int, help="Optional exact Unicode code point offset")
    parser.add_argument("--lang", choices=SUPPORTED, default="ja")
    parser.add_argument("--target-lang", choices=("ru", "en"), default="ru")
    parser.add_argument("--translation")
    parser.add_argument("--alignment-file", type=Path)
    parser.add_argument("--model", default=settings.translation_alignment_model)
    parser.add_argument("--batch-size", type=int, default=settings.translation_alignment_batch_size)
    defaults = WordAlignmentProfile()
    parser.add_argument("--min-similarity", type=float, default=defaults.min_similarity)
    parser.add_argument("--min-margin", type=float, default=defaults.min_margin)
    parser.add_argument("--min-candidate-margin", type=float, default=defaults.min_candidate_margin)
    parser.add_argument("--max-span-words", type=int, default=defaults.max_span_words)
    parser.add_argument("--top", type=int, default=5, help="Number of ranked spans printed, not a search limit")
    args = parser.parse_args()
    if args.top < 1:
        parser.error("--top must be positive")
    if args.benchmark and any((args.lemma, args.phrase, args.source_start is not None,
                               args.translation is not None, args.alignment_file)):
        parser.error("Benchmark uses its own text, translation and source occurrences")
    try:
        profile = WordAlignmentProfile(min_similarity=args.min_similarity, min_margin=args.min_margin,
                                       min_candidate_margin=args.min_candidate_margin, max_span_words=args.max_span_words)
        provider = LabseEmbeddingProvider(args.model, batch_size=args.batch_size, local_files_only=True)
    except ValueError as exc:
        parser.error(str(exc))
    aligner = WordPhraseAligner(provider, profile)
    print(json.dumps({"model": args.model, "local_files_only": True, "profile": asdict(profile)}))
    start = time.perf_counter()
    success = _benchmark(aligner, args.top) if args.benchmark else _diagnose(args, aligner, parser)
    print(json.dumps({"elapsed_seconds_including_load": time.perf_counter()-start}))
    if not success:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
