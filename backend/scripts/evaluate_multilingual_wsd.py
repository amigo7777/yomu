"""Small multilingual smoke corpus against the installed dictionary revisions.

Read-only; supplied reference translations, no MT, optional cached local LaBSE.
Expected meanings are human review criteria, not automatic accuracy labels.
"""
import argparse
from collections import Counter
from dataclasses import dataclass
import json

from app.config import settings
from app.db import SessionLocal
from app.kb.candidates import DictionaryCandidateGenerator
from app.nlp import analyze
from app.nlp.dictionary_candidates import lookup_forms
from app.nlp.alignment.labse import LabseEmbeddingProvider
from app.nlp.wsd import build_context, word_occurrences, WordSenseDisambiguator, SemanticRanker
from app.nlp.wsd.senses import sense_key, evidence_gloss


@dataclass(frozen=True)
class Case:
    name: str
    lang: str
    text: str
    lemma: str
    target: str
    translation: str
    expected: str


CASES = (
    Case("ja-school", "ja", "学校で本を読んだ。", "学校", "ru", "Я читал книгу в школе.", "школа"),
    Case("ja-hand-en", "ja", "手を洗った。", "手", "en", "He washed his hands.", "hand; arm"),
    Case("ko-food", "ko", "밥을 먹었다.", "먹다", "ru", "Он ел рис.", "есть; кушать"),
    Case("ko-medicine", "ko", "약을 먹는다.", "먹다", "ru", "Он принимает лекарство.", "принимать (лекарство)"),
    Case("ko-age", "ko", "나이를 먹는다.", "먹다", "ru", "Он стареет.", "стареть; прибавляться (о годах)"),
    Case("ko-study-en", "ko", "공부했다.", "공부하다", "en", "I studied.", "study"),
    Case("en-book-noun", "en", "I read a book.", "book", "ru", "Я читаю книгу.", "книга"),
    Case("en-book-verb", "en", "They book a room.", "book", "ru", "Они бронируют номер.", "бронировать; резервировать"),
    Case("ru-child-en", "ru", "Дети читают.", "ребёнок", "en", "The children read.", "child"),
    Case("ru-book-en", "ru", "Я читаю книги.", "книга", "en", "I read books.", "book; volume"),
)


def occurrence_context(case):
    occurrences = word_occurrences(case.text, analyze(case.lang, case.text))
    indexes = [i for i, o in enumerate(occurrences) if o.token.get("l") == case.lemma]
    if len(indexes) != 1:
        raise ValueError(f"{case.name}: expected exactly one analyzed lemma {case.lemma}")
    return build_context(case.text, case.lang, occurrences, indexes[0],
                         translation=case.translation, target_lang=case.target)


def evaluate_case(case, generator, ranker=None):
    ctx = occurrence_context(case)
    candidates = generator.generate(case.lang, ctx.occurrence.token)
    lexical = WordSenseDisambiguator().resolve(ctx, candidates)
    semantic = ranker.rank_assessments(lexical) if ranker else None
    def candidate(index):
        if index is None:
            return None
        row = lexical.assessments[index]
        c = row.candidate
        return {"index": index, "gloss": evidence_gloss(c, row.excluded_alternatives),
                "gloss_lang": c.gloss_lang, "headword": c.headword, "form_match": c.form_match,
                "sense_ids": sorted({o.sense_id for o in c.origins if o.sense_id is not None}),
                "datasets": sorted({o.dataset_key for o in c.origins if o.dataset_key}),
                "matches": [m.target_text for m in row.matches]}
    key_counts = Counter(k for c in candidates if (k := sense_key(c)) is not None)
    row = {
        "case": case.name, "source": case.text, "target": case.translation,
        "lemma": case.lemma, "pos": ctx.occurrence.token.get("p"), "expected_meaning": case.expected,
        "candidates": len(candidates),
        "native_single_senses": len(key_counts),
        "linked_candidates": sum(n for n in key_counts.values() if n > 1),
        "excluded_alternatives": sorted({p for a in lexical.assessments for p in a.excluded_alternatives}),
        "lexical": {"status": lexical.status, "reason": lexical.reason,
                    "suggestion": candidate(lexical.suggested_index),
                    "supported": [candidate(i) for i, a in enumerate(lexical.assessments) if a.status == "supported"]},
    }
    if not candidates:
        row["searched_headwords"] = list(lookup_forms(ctx.occurrence.token, case.lang))
    if semantic is not None:
        row["semantic"] = {"status": semantic.status, "reason": semantic.reason,
                           "margin": semantic.margin, "top_evidence": candidate(semantic.top_index),
                           "suggestion": candidate(semantic.suggested_index)}
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--semantic", action="store_true", help="Also rank with locally cached LaBSE")
    args = parser.parse_args()
    ranker = SemanticRanker(LabseEmbeddingProvider(
        settings.translation_alignment_model, batch_size=settings.translation_alignment_batch_size,
        local_files_only=True)) if args.semantic else None
    rows = []
    with SessionLocal() as db:
        generator = DictionaryCandidateGenerator(db)
        for case in CASES:
            row = evaluate_case(case, generator, ranker)
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False))
            if row.get("semantic", {}).get("reason") == "embedding_unavailable":
                break
    summary = {"cases": len(rows), "planned_cases": len(CASES),
               "cases_without_candidates": sum(not row["candidates"] for row in rows),
               "lexical_statuses": dict(Counter(row["lexical"]["status"] for row in rows)),
               "semantic_statuses": dict(Counter(row["semantic"]["status"] for row in rows if "semantic" in row)),
               "accuracy": "manual_review_required"}
    print(json.dumps({"summary": summary}, ensure_ascii=False))
    if len(rows) != len(CASES) or any(row.get("semantic", {}).get("reason") == "embedding_unavailable" for row in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
