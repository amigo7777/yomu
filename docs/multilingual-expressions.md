# Stage 7.5 — Multilingual expressions

The Yomu reader recognizes **possible** idioms, conventional combinations and
phrasal verbs, independently of single-word dictionary evidence. The first
reference catalog consists of 25 original teaching entries (JA 6, KO 6,
EN 7, RU 6), with concise glosses for every currently supported target of the
source language. It is not a comprehensive corpus nor a verified dictionary
of all figurative meanings.

## Recognition

- `backend/app/nlp/expressions.py` contains the data contract (`Entry`,
  `Atom`, `ExpressionMatch`), versioned reference catalog and pure recognizer.
  Entries have a stable ID, source language, canonical form, category, per-language
  glosses and one or more bounded token patterns. Add entries with original or
  appropriately licensed glosses and representative positive/negative cases.
- Reuse the existing source analyzer and sentence segmenter. Patterns can use
  exact word surfaces (e.g. Korean case particles attached to a word) or lemmas
  with POS guards (e.g. `give` / `gave`, `洗う` / `洗った`).
  Explicit variants cover a few constructions, such as `give it up` and
  `водил меня за нос`; arbitrary gaps and arbitrary word order are not guessed.
- Match consecutive whole word tokens with only horizontal whitespace between
  them, never across punctuation, a new line or sentence boundaries. Prefer
  the longest overlapping registered pattern, then a deterministic source
  position/ID order. Distinct repeated occurrences retain their offsets.
- Return the original surface, Unicode-code-point half-open span, canonical
  form, requested-language gloss, type, source and version. Status is always
  `candidate`: matching `break the ice` does not prove that the speaker meant
  the idiom rather than actual ice. The expression's glossary does not prove
  a particular target span or a WSD-selected sense.

No database writes, schema changes, migrations, dictionary reimport, new
dependencies, translation/embedding model calls or downloads are introduced
by recognition. Ordinary translation, word-level WSD and cache keys are
unchanged. Existing word meaning calls still perform their usual optional MT.

## API and reader

Authenticated `POST /api/lookup/expressions` is a source-only optional lookup;
it requires no translation or alignment and can also be reused in a future
subtitle reader. Text is limited to 3000 code points. Use an optional
paired selection that matches server word boundaries; missing or null
selection returns all results. Selection contains or is wholly contained
within a matched range; partial overlap is not returned.

Example request:
```json
{
  "lang": "en",
  "target_lang": "ru",
  "text": "He gave up.",
  "source_start": 3,
  "source_end": 7,
  "offset_encoding": "unicode_codepoint"
}
```

The result contains `expressions` with `canonical: "give up"`,
`surface: "gave up"`, `start: 3`, `end: 10`, a Russian gloss and
`status: "candidate"`. Source/target languages and requested offsets are
echoed. The reader validates these fields and the exact source slice before
showing a result; changing the selected occurrence or language aborts the
optional old request.

`POST /api/lookup/meanings` additionally returns full-source expressions on
the first page only (not per word and not repeated on subsequent pages).
The reader shows them in the grammar/word breakdown separately from the
individual words, and retains existing word-level meanings. `/lookup/context`
also exposes expression candidates intersecting the selection by containment,
separately from lexical/semantic/alignment status. They do not promote
an uncertain alignment or replace its target span.

Reader: click a component of a registered expression to see its glossary
without requesting a sentence translation; translate a paragraph or sentence
with grammatical analysis enabled to see the registered expressions in the
word breakdown. Direct context phrase matching displays the independent
glossary as well. Changing target language switches expression glosses.
Stage 7.6 also connects ordinary word cards to this selector:
[Dictionary target language](dictionary-target-language.md).

## Verification

```powershell
cd backend
python -m pytest tests/test_expressions.py -v
python -m pytest tests/ -q
cd ..
docker compose up -d --build api worker web
docker compose exec api python -m scripts.evaluate_expressions
docker compose exec api python -m scripts.evaluate_expressions --lang ja --target-lang en
docker compose exec api python -m scripts.evaluate_expressions --lang ru --target-lang ja
```

The default diagnostic contains 35 cases covering registered entries,
inflection, alternate spellings, punctuation and repeated offsets; the
pytest corpus checks all supported target languages for each case. This is
a test of recognition mechanics, **not** a measurement of figurative-sense
accuracy or dictionary coverage.

Examples for the reader: `気をつけた。` / `足を洗った。`,
`발이 넓었다.`, `He gave up.`, `She broke the ice.`,
`Она взяла себя в руки.`. Verify the literal ice example remains a candidate.

Future corpus expansion and contextual distinction of literal and figurative
senses can use the existing dictionary/semantic infrastructure without
silently treating all surface matches as confirmed idioms. Personal
vocabulary entries are intentionally unchanged.
