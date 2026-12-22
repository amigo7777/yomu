# 7.4 — Multilingual WSD

The existing WSD, semantic ranking and word alignment operate on candidates from
all four source analyzers (JA/KO/EN/RU), for RU/EN target sentences. Other target
languages are deliberately not enabled in the context API in this stage.

## Native senses

A normalized lexicon candidate with exclusively one explicit native identity can
have several language representations. The key is source language, headword,
reading, dataset key and version, entry ID and sense ID. Legacy candidates,
different dataset versions and candidates with multiple contributing distinct
senses are not linked by guesswork. No data migration is required.

* Keep every assessment and score. For semantic ranking and candidate ranking
  on a target span, compare the best scoring compatible representation of the
  winning sense against the best scoring **different** candidate/sense. Do not
  treat linked RU and EN glosses as two competing meanings.
* A lexical suggestion of one representation is compatible with a semantic or
  span winner of an explicitly linked representation. All thresholds, budgets,
  conflicting readings, ambiguous span boundaries and repeated-word abstentions
  remain. With only one distinct sense, semantic margin is not defined; lexical
  evidence may still be available.
* A unique compatible target-language sibling is returned as suggested_index
  (or suggested_candidate_index); top_index and ranked rows still identify the
  actual evidence winner. They may therefore have different indices. Original
  origins and gloss IDs stay in the response. No legacy EN/RU gloss pairing is
  inferred or persisted.

## Morphology

English target matching reuses the already installed English analyzer once per
target sentence in a resolver; matches a dictionary form against the contextual
target lemma (children → child, went → go), retaining exact original offsets.
An opposite noun/verb POS does not create new single-word inflection evidence.
No isolated gloss lemmatization, stem guessing or MT call. On English analyzer
failure exact lexical matching remains.

Russian target matching also compares a dictionary form directly with a unique
known target lemma. For example, "есть" has ambiguous standalone analyses, but
"ел" has the unique lemma "есть". This yields inflection evidence for the
food sense of Korean 먹다 without accepting a guessed lemma for an ambiguous
target form (e.g. "стали"). Original target offsets are retained.

## Russian source spelling fallback

The native lexicon may store headwords with stress marks or without ё. For a
Russian lemma, try exact lemma/surface, then stress variants preserving ё, then
stress variants with ё replaced by е. Only the strongest tier with usable
POS-compatible glosses is returned; alternatives within that tier remain
separate. Never generate ё from е or shift an explicitly supplied stress.
The bounded expansion uses the existing (language, headword) index; no table
scan, extra query, reverse dictionary or synthetic gloss is needed. It applies
to native lexicons only, for Cyrillic words up to 32 characters and 10 vowels.
Candidate form_match identifies fallback, and entries retain the stored
headword and source sense IDs. Spelling fallback is not proof of sense identity.
If none of the keys exist, the system still returns no_candidates.

A narrow WikDict EN→RU quality guard handles mixed noun/verb alternatives inside
one source-declared sense, e.g. noun book with "кни́га; заброни́ровать".
Only a known single-word opposite POS can be excluded, and only if a compatible
single-word alternative exists in the same sense. Unknown, ambiguous,
multiword and entirely transposed groups are retained. The guard affects
contextual evidence, top-level dictionary gloss and paragraph gloss display.
The original imported gloss and provenance remain unchanged; excluded_alternatives
explains the filter in the API. Reader context suggestions omit those alternatives.
This is a heuristic, not general lexicographic correction.

Kiwi's explicit noun/root + XSV/XSA derivation now produces aggregate VV/VA POS
(e.g. 공부했다, 행복했다). Original morpheme tags, surface, reading and offsets
remain unchanged. Existing saved book tokens and cached compact Korean grammar
summaries are corrected on read without reimporting books or retranslating text.

## Run locally

No .env changes, dependencies, model downloads, database migration or reimport
required after the 7.3 dictionaries are installed.

```powershell
cd backend
python -m pytest tests/test_multilingual_wsd.py -v
python -m pytest tests/ -q
cd ..
docker compose up -d --build api worker web
docker compose exec api python -m scripts.evaluate_multilingual_wsd
docker compose exec api python -m scripts.evaluate_multilingual_wsd --semantic
```

The smoke script queries installed dictionaries using ten hand-selected
sentences and supplied reference translations. It reports candidate counts,
linked representations, excluded alternatives, exact target matches,
suggestions, margins and expected meaning for manual review. Candidate evidence
also includes the stored headword and form_match; missing cases list searched
keys. The "ru-child-en" case is retained even if the installed dictionary lacks
the entry, and "ru-book-en" checks plural English inflection with a known
Russian dictionary headword.
The semantic run uses only local LaBSE files; no model is downloaded.
A real ambiguous case is not an execution failure; missing model files are.
Synthetic vector tests verify logic and arithmetic, not measured LaBSE quality.
Do not claim accuracy or tune thresholds from this small corpus. A distinction
between contextual candidates and verified translations remains necessary.

Automatic paragraph glosses stay lexical-first without loading LaBSE for every
word; explicit "Сопоставить" uses the existing bounded/shared encoder. Main
translation and cache keys are not changed. Stage 7.5 (phrases/idioms), 7.6
(dictionary display language) and 7.7 (personal vocabulary) remain separate.
