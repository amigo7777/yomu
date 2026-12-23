# Stage 7.6 — Dictionary target language

Reader's existing translation selector now controls ordinary word cards as
well as sentence, paragraph, contextual and expression results. The source
language and exact selected token stay unchanged. All nine supported
translation pairs share the same validation as the translation endpoint:

| Source | Target |
| --- | --- |
| Japanese | Russian, English |
| Korean | Russian, English |
| English | Russian, Japanese |
| Russian | English, Japanese, Korean |

## API

`POST /lookup` (existing bearer authentication):

```json
{
  "lang": "ja",
  "target_lang": "en",
  "token": {"s": "手", "l": "手", "r": "て", "p": "名詞"},
  "context": "手を上げた。"
}
```

Omitting `target_lang` retains the historical default (Russian, except
English for Russian source). Unsupported pairs return 422. Responses
add `source_lang`, `target_lang`, `translation_lang` and
`supplemental_glosses`. The latter contains labelled groups with
`lang`, `values` and `dataset_keys` for alternative dictionary
languages, not linked senses or translations of the current sense. A
missing main value has null translation and translation language.
The existing entry fields and source/trust information remain available.

One indexed read finds native records; existing POS, spelling and reading
checks still apply, and compatible Japanese legacy readings retain priority
over WikDict where appropriate. Legacy glosses are extracted by their
explicit language. Russian enrichment is only a Russian target fallback.
If the requested dictionary data is absent, direct isolated-word MT is
attempted rather than translating an English/Russian dictionary gloss via
a pivot. Clear wrong-script or degenerate MT outputs are omitted; this
heuristic does not guarantee linguistic correctness. The card reports
dictionary, enrichment, local auto-translation or no result separately.
All language pairs require local MADLAD (since stage 8.2); this change adds no remote
provider integration. Explicit pre-existing JA/KO → RU provider settings
are retained.

Word cache keys are versioned (`word-v3:`) and include source, target,
provider/model configuration and context only for existing context-sensitive
remote configuration. Old keys are not deleted or reused. Failed/invalid
MT is not cached; fallback MT carries the actual provider instead of the
shared last-provider field.

Articles, particles, Russian grammatical descriptions and Cyrillic
pronunciation cards are independent of the chosen lexical target. Name
transcription is explicitly tagged Russian, not an English translation.
Kanji meanings use the requested language when available and label any
other-language fallback.

## Reader behavior and limitations

Changing language re-requests the selected word, aborts the obsolete
browser request, clears the old card result and checks source, target,
actual value language and selected surface before rendering. Selecting
a different word also cancels the previous request. Server-side inference
may still finish after a client abort. The open sentence/paragraph card
continues to use the previous stage's replacement behavior.

Dictionaries are not available in equal depth for every pair. Other-language
dictionary glosses are available in a collapsed-by-default “Значения на
других языках” disclosure with explicit language labels. Opening or closing
it requires no additional API request. It starts closed again on a new word
selection or target language; direct MT is a
last resort, not validated dictionary content. This does not add a new
dictionary dataset, automatic WSD claim, model, environment variable or
database migration.

Stage 7.6 originally limited personal vocabulary saving to the historical
target. Stage 7.7 removes this restriction through a separate language-aware
value table; see [Multilingual personal vocabulary](multilingual-personal-vocabulary.md).
An unavailable translation may still be saved as null, never as an unrelated
foreign-language gloss.

## Verification

From the repository root in PowerShell:

```powershell
docker compose up -d --build api worker web
cd backend
python -m pytest tests/test_dictionary_target_language.py tests/test_multilingual_lexicon.py -v
python -m pytest tests/ -q
```

Check reader cards with imported dictionaries on the actual deployment:
- Japanese 手: RU → EN → RU without closing the selected word or sentence.
- Korean 책: RU → EN; Korean proper names retain explicitly labelled
  Cyrillic pronunciation.
- English book: RU → JA; a/the remain grammar cards.
- Russian книгу: EN → JA → KO → EN. For missing native target data,
  expect a labelled local auto-translation or unavailable result; English
  dictionary values are hidden until “Значения на других языках” is
  expanded. Select another word or target language and verify it starts
  closed again.
- Switch quickly with a request pending; the old language must not replace
  the new result. Stage 7.7 allows saving the selected target independently
  of other saved languages.

Frontend tests: `npm test`, `npm run typecheck`, `npm run build` and optional
Playwright browser scenarios (`npm run test:browser`, see test file for setup).
The automated browser scenarios mock API responses; live MT and installed
dictionary content must also be verified on the deployment.
