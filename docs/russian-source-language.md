# Stage 6.7 — Russian source language

Russian becomes an optional book source without changing the existing JA/KO/EN
pipelines. The shared registry and the existing Russian sentence segmenter
are reused; no new model, dependency, configuration variable or database
migration is required.

## Translation directions

| Source | Targets | Default |
| --- | --- | --- |
| JA | RU, EN | RU |
| KO | RU, EN | RU |
| EN | RU, JA | RU |
| RU | EN, JA, KO | EN |

The new directions require local MADLAD/NLLB for both primary and optional
fallback providers. An unsupported or same-language pair is rejected.
MADLAD uses `<2en>`, `<2ja>` or `<2ko>`; NLLB uses
`rus_Cyrl` as source and the corresponding `eng_Latn`, `jpn_Jpan` or
`kor_Hang` target. Existing context grouping and sentence alignment are
not expanded in this stage. Russian sentences are translated separately
using the registered segmenter. Translation cache keys separate the
directions and version the Russian analyzer independently.

## Reading and morphology

- TXT: UTF-8 (including BOM) and Windows-1251; existing EPUB/FB2 import
  paths use the shared registry.
- The Russian analyzer lazily loads the installed pymorphy3 dictionary.
  It preserves original word surfaces, punctuation and whitespace. It
  reports lemmas and morphological features using the highest-ranked
  dictionary parse, not a contextual tagger. Homographs may be ambiguous.
  Foreign words and digits have no invented Russian morphological analysis.
- Exact server sentence offsets are used for translation and context,
  including abbreviations and Unicode code-point offsets.
- Reader defaults to English for Russian books. Switching EN/JA/KO
  refreshes the open sentence/paragraph translation without closing it.
- Word lookup and personal vocabulary use English glosses consistently
  for Russian words; the text translation selector does not change this
  fixed vocabulary language. Existing English dictionary entries are
  preferred when present; otherwise the local model translates the lemma.
  No Russian-English dictionary dataset is bundled in this change.
- Contextual lookup uses the existing lexical/semantic/span pipeline
  for single-sentence RU → EN. Japanese and Korean target span matchers
  are not enabled. Russian CEFR and automatic multi-sentence alignment are deliberately deferred.
  Stage 6.8 adds [Russian grammar recognition](russian-grammar.md).

## Verification

Run the backend tests from `backend`:

```powershell
python -m pytest tests/test_russian_source.py tests/test_translation_languages.py tests/test_context_lookup_api.py -v
python -m pytest tests/ -q
```

From `frontend`, use `npm test`, `npm run typecheck` and `npm run build`.
The optional `npm run test:browser` suite exercises the Russian reader and
the existing languages with mocked API responses.

From the project root rebuild the services:

```powershell
docker compose up -d --build api worker web
docker compose exec api python -c "from app import nlp; import json; print(json.dumps(nlp.analyze('ru', 'Дети читали интересную книгу.'), ensure_ascii=False, indent=2))"
```

Load a short Russian TXT book, click «читали», and open its sentence.
Change the language EN → JA → KO → EN. Verify that the translation
panel remains open, the word card stays English, and the saved lemma is
«читать». Check the morphology of «книгу» in the grammar panel as well.
Repeat a JA → RU translation to check backward compatibility.

Provider tests exercise model routing, token codes, cache isolation,
fallback safety and responses using test doubles. Actual translation
quality and speed must be verified with locally installed model weights.
