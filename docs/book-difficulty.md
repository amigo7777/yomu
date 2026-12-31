# Stage 9.7 — Book difficulty and recommendations

The reader and machine translation pipeline are unchanged. Assessment is
read-only and uses stored paragraph text and analyzer tokens. It does not
run MADLAD, LaBSE, TTS, or a fresh morphological analysis. There is no
new persisted model, environmental variable, database migration or cache.

## Sampling and measures

- Select at most 16 paragraph indices evenly spaced over the entire ready
  book (including beginning and end if there are at least two paragraphs).
  Source paragraphs longer than 2,000 codepoints, missing indices and malformed
  token streams are skipped; report both requested and analyzed counts.
  The result describes **the sample**, not a statistically representative
  or exhaustive examination of the book. Short excerpts can be misleading.
- Count occurrences of content tokens and distinct lemmas. We use the existing
  per-language POS, excluding flagged names in Japanese/Korean and PROPN in
  English, along with function words, punctuation, and numbers. Russian
  analyzer does not reliably distinguish personal names. Korean uses the
  head of each eojeol and Japanese uses merged lexical tokens. Hence counts
  are not directly comparable between languages; no cross-language scoring.
- Use only level labels in the existing `dict_entries` data. A lexical
  occurrence with conflicting/missing level evidence is unlabelled. A known
  Japanese base reading (or exact word-form reading) must match a dictionary
  reading; without reading, all matching rows must agree. English uses the
  lexical head for contractions. Russian has no level dataset. Report raw
  counts, the share of tagged occurrences and the unlabelled count.
- An optional descriptive lexical reference is the first level whose
  cumulative frequency reaches 80% of *labelled occurrences* (sorted from
  easiest to hardest). Require at least 20 labelled occurrences AND at
  least 50% coverage of content occurrences. These are engineering heuristics,
  not calibrated JLPT/TOPIK/CEFR certification thresholds. An unlabelled
  word is not inferred to be advanced. A book with only English gloss
  translations can still have explicit JLPT levels.
- Compute mean number of analyzer word tokens in nonempty sentence segments
  (using exact stored offsets and the existing per-language segmenter).
  Run the existing grammar recognizers on complete stored paragraphs with
  the required morphology/dependency metadata. Report the count of candidate
  spans, distinct pattern IDs, candidate density per 100 word tokens from
  grammar-analyzed paragraphs, and grammar coverage. Overlapping constructions
  can both count; this is not a grammar proficiency score. Korean has no
  pattern recognizer; legacy English/Russian books may lack the necessary
  metadata. Reprocessing such books through the existing pipeline may help.

## Personal lexical evidence

For the authenticated user and book source language, intersect sampled
lemmas with the personal vocabulary. Separately count occurrences whose
lemma has any eligible FSRS card in State.Review, using the same eligibility
rules as study and statistics. Saved words and words at Review are not
the same. One lemma is counted at most once per occurrence even when the
user has several target-language cards. This is a conservative record of
review-stage lemma coverage, not an actual probability of comprehension:
it ignores unrecorded knowledge and cannot distinguish individual senses
or homonymous readings of a lemma. No data are inferred from another user.

## API and selection

Authenticated GET `/api/difficulty/books/{book_id}` — same access rules as
reading (owned, public or unlisted by ID; other private books return 404).
Not-ready books return 409. GET
`/api/difficulty/recommendations?lang=ja|ko|en|ru` considers at most eight
most recently added ready, owned or public books in that language, excluding
other users' unlisted books. Exclude samples with fewer than 20 content
occurrences or without a measurable sentence. Rank by descending exact
Review-lemma coverage, then ascending mean sentence length, then book ID.
If no matching Review evidence exists, disclose that the order is merely
by sentence length. The selection is not a search across a whole catalogue.
Every response is private (`Cache-Control: no-store`). Queries are bounded by
sample count and length; dictionary/vocabulary queries batch up to 500
distinct headwords, using existing indexes. No new background job.

## Local verification

From backend: `python -m pytest tests/test_book_difficulty.py -v`.
From frontend: `npm run typecheck`, `npm test`, `npm run build`.
Optional browser test with Playwright and Chromium:
`node tests/book-difficulty.browser.cjs`.

In Docker rebuild API and web. Open Library and click "Оценить сложность"
on a ready book. Check the sample counts and available labels; test a book
in each language. Select "Подобрать книги по моему словарю", choose a
language, and click the button. Save a word in the chosen language and move
an eligible card to Review; a fresh assessment should reflect that evidence
if the lemma occurs in the sample. No new settings in .env.
