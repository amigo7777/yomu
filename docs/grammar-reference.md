# Stage 9.5 — Multilingual grammar reference

The Reader's existing grammar explanations and the new reference use stable,
language-scoped identities. The catalog does not change morphological analysis,
sentence/word alignment, translation requests, or the FSRS schedule.

## Initial content and limits

| Source language | Existing entries reused | New rule-reference entries |
| --- | ---: | ---: |
| Japanese | 64 | 10 |
| Korean | 41 | 0 |
| English | 2 article lessons (a/an, the) | 19 |
| Russian | 0 | 11 |

147 entries on a clean seed (manual database articles may change the count).
Japanese and Korean function-word lessons come from the existing
`grammar_items` table, not a second copy of the JSON seeds. Manually edited
and reviewed rows are read as-is. English articles use the same generator as
Reader. Rule-reference lessons document the existing JA/EN/RU recognizers;
all their current pattern IDs are supported, including English passive
variants grouped into a single lesson. Korean currently has morphology and
function-word lessons, not a sentence-level construction recognizer.

Explanations are in Russian, independent of the selected translation language.
Examples are short original instructional sentences, with Russian translations
where relevant. Seed levels are indicative study labels, not a certified
syllabus. New entries have no invented exam level. Seed and rule-reference
articles with status `auto` are marked as not reviewed by an editor;
a recognized construction in Reader remains a *candidate* even when its
reference article has been reviewed. The reference does not assert that a
particular interpretation of the original passage is confirmed.

## Interface

- Open «Грамматика» in the top navigation. Select the language, search
  by rule/form/explanation/example, and filter by category or available level.
- Click a lesson to read the explanation, examples and review status. Use
  «Озвучить пример» to play the original example using the same local TTS
  provider, voice choice and speech rate as Reader and Study.
- Reader links from a grammar card or morpheme's explanation use the exact
  reference identity returned by the backend, preserving distinctions such as
  Japanese `な` (particle) vs. `な@助動詞` (attributive copula) and Korean
  `는@ETM` (attributive ending) vs. `은/는` (topic particle).
  Recognized constructions link using their pattern ID. Links open a new tab
  so the original reading position and current card remain open.
  A missing reference shows an unavailable message, never a guessed article.

## API

Authenticated `GET /api/grammar?lang=ja` (also `ko`, `en`, `ru`).
Returns `{lang, explanation_lang: "ru", entries: [...]}`. Each entry contains
`reference_id`, `title`, `explanation`, `kind`, `level`, `aliases`,
`examples` (source and Russian text), `pattern_ids`, `source` and
`review_status`. An unsupported or missing language returns HTTP 422.
Reference IDs are namespaced (`item:`, `article:`, `pattern:`) and scoped by
language. Passive pattern IDs are explicitly mapped to one article.
`GET /api/grammar` uses one query for existing grammar rows and local rule
metadata: no translation, embeddings, model downloads, database writes,
new tables, .env options or dependencies. The client filters the small
language-specific catalog locally, with no request for each keystroke.
The existing `/lookup` response receives an additive optional reference ID
inside grammar views; old clients remain compatible.

## Verify

From the repository root:

```powershell
docker compose up -d --build api worker web
cd backend
python -m pytest tests/test_grammar_reference.py tests/test_contextual_grammar.py tests/test_name_and_article_cards.py -v
python -m pytest tests/ -q
cd ../frontend
npm install
npm run typecheck
npm test
npm run build
# Optional Chromium tests (mock API/speech, not genuine acoustic evaluation):
npm install --no-save --package-lock=false playwright
npx playwright install chromium
node tests/grammar-reference.browser.cjs
npm run test:browser
node tests/study.browser.cjs
node tests/tts.browser.cjs
```

Open the new page. Check all four languages, search for `ていた`, `Passive`,
`는` and `Составное будущее время`, try the category/level filters and local
speech, then follow a Reader grammar reference. In the Japanese example
`静かな谷`, the article must explain the attributive copula, not the
sentence-final particle. Check that the Reader stays open in its original tab.

## Roadmap boundary

Stage 9.4 remains browser-local speech. A neural/server TTS provider is
explicitly deferred until after the core roadmap: evaluate pronunciation,
commercial-use licensing and resource cost, then design audio caching and
provider selection. Real Android/iOS device checks remain a follow-up.
Stage 9.5 uses existing local speech only; neither a neural TTS model nor a
new extended Korean pattern recognizer is added here.
