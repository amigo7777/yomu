# Stage 9.8 — Adaptive Learning System

## Guided study without a second scheduler

The existing study page remains the unrestricted FSRS queue. Its "Адаптивное
занятие" link opens `/study/adaptive`, which uses the same context flashcards,
answer ratings, review identity, concurrency checks, and existing
`POST /api/study/review`. No translations or new learning materials are
generated. The guided mode controls the daily **number of answers** and
which eligible cards are offered next (review before new). The user's
existing due dates, FSRS memory model and retention setting are unchanged.

- Select a supported source/target pair and a daily goal of 10, 20, or
  40 answers (default 20 when entering the page; the API accepts 5–60).
- Counts include responses already recorded in ordinary or guided mode for
  that pair, on the user's current local calendar day (browser IANA zone).
  A retry of the same word is another response. They are not a count of
  distinct words, nor a duration estimate.
- An initial response is StudyReview.revision == 1, corresponding to the
  first answered card for the currently retained vocabulary value. Recent
  recall uses only revisions > 1 during the last seven local calendar
  days (including today), excluding future timestamps. Again means not
  recalled; Hard, Good, Easy are counted as recalled, as in statistics.
  Deleted/reset cards may remove history. These are self-reported answers
  and do not measure certified proficiency.
- The model chooses a pace from recent repeated-answer evidence:

| Evidence | Pace | Maximum new cards per local day |
|---|---|---:|
| Fewer than 10 repeated answers | Cautious | 2 |
| At least 10 and recall < 70% | Consolidate | 0 |
| At least 10 and recall 70% to < 85% | Steady | 4 |
| At least 10 and recall >= 85% | Expand | 8 |

Additionally, the maximum never exceeds floor(goal/4). These constants
are explicit heuristics, not trained, validated or a test of language
proficiency. Ordinary study remains available to override the guided plan.

Let remaining = max(0, goal - answers_today), scheduled_due be the number
of already scheduled cards currently due, and new_due the number of
unscheduled eligible cards currently due. The next steps in the snapshot:

- planned_reviews = min(scheduled_due, remaining)
- planned_new = min(new_due, max(0, new_daily_limit - new_today),
  remaining - planned_reviews)

If there is any planned review, the next card is the earliest due
scheduled one (then item ID); otherwise, if planned_new > 0, select an
eligible new card. No future cards offered. The plan stops when the goal
or new-card allowance is met, or there are no eligible due cards. It
explicitly distinguishes those conditions from an empty vocabulary.
The two planned counts are a snapshot, not a guarantee: a reviewed
card can become due again, and the next request recomputes the plan
from the actual persisted history. A concurrent change can also invalidate
a displayed card; the existing review conflict response forces refresh.
There is no persisted goal preference or hard daily quota across tabs.
The same stored answers count when reopening the adaptive view.

## Reading practice

Use the latest explicit reading position for an unfinished accessible
ready book in the selected source language. Show the marked paragraph
and open the book normally (no automatic repositioning). A link to the
existing difficulty/recommendations page preselects the source language;
assessment is only performed when requested, not after every review.
This integrates previously completed personalized reading and study
modules without generating or rewriting book content.

## API and implementation

Authenticated GET `/api/learning/plan?lang=ja&target_lang=ru&goal=20&tz=Europe/Moscow`
returns a typed response: counts, date, pace, stop/action reason,
recommended workload, existing StudyQueueOut with the next allowed
card, and optional ReadingHint. Only current user's eligible cards and
reading positions are considered, with existing book visibility rules.
The response is private (Cache-Control: no-store). It is read-only;
query aggregates run in the database, and no new NLP or inference is
performed. No environmental settings, dependencies or tables required.

## Verification

- Backend: `python -m pytest tests/test_adaptive_learning.py tests/test_study.py -v`.
- Frontend: `npm run typecheck`, `npm test`, `npm run build`.
- Optional real browser with mocked API and installed Playwright/Chromium:
  `node tests/adaptive-learning.browser.cjs` (plus existing study and difficulty browser tests).
- Docker: rebuild api and web. Open "Повторение" → "Адаптивное занятие".
  Select the desired pair/goal, rate a card, verify that answered counts
  and planned amounts update, change languages to verify isolation, and
  verify the ordinary queue is still unrestricted.

## Deferred improvements (not part of stage 9.8)

- Neural TTS provider, including a mobile-friendly fallback.
- Additional level-tagged vocabulary datasets for English (CEFR) and
  Korean (TOPIK), Russian difficulty methodology (CEFR/TRKI), Korean
  grammatical pattern recognition, and validation of difficulty estimates
  on independently graded corpora.
- Evaluate the adaptive workload heuristics with real learning outcomes
  before treating them as predictive or calibrated. Future task generation
  and more detailed learning paths are optional follow-ups.
