# Stage 6.8 — Russian Grammar Recognition

Russian grammar recognition plugs into the established language-module
registry and the existing `grammar_patterns` response contract. It does
not change MADLAD, NLLB, sentence alignment, gloss resolution, or other
language modules.

## Covered constructions

| Candidate | Example | Evidence |
| --- | --- | --- |
| Adjective/noun agreement | интересную книгу | Compatible case, number and gender (gender only in singular) |
| Preposition/case government | в большой комнате | A common explicit preposition's allowed case(s), compatible nominal and optional adjective(s) |
| Subject/verb agreement | Дети читали, Мы читаем | Adjacent or narrowly separated nominative noun/pronoun and finite verb; number, person or past-tense gender when applicable |
| Compound future | буду читать, не буду читать | Future form of быть + imperfective infinitive |
| Modal constructions | могу читать, нужно идти, нельзя шуметь | Selected modal verbs/predicates + infinitive |
| Reflexive verb forms | учиться, умывается | Compatible verbal dictionary form ending in -ся/-сь |
| Subjunctive | читал бы, бы я пришёл | Past form + nearby particle бы/б |

The recognizer uses machine-readable OpenCorpora-style features from the
existing pymorphy3 pass, not Russian presentation strings. Up to seven
distinct additional analyses of the same lexeme/POS (and equally ranked
finite-verb alternatives) preserve local ambiguity without selecting a
different displayed lemma or POS. For example, the isolated form
`читаем` may have a non-verbal primary dictionary analysis; the local
subject/verb rule can suggest its verbal interpretation in `мы читаем`.
The original word card still uses the primary dictionary analysis.

Compatible forms can leave multiple possible cases; they are not silently
reduced to one. The nearby preposition may narrow cases when a matching
nominal phrase is recognized. No candidate spans punctuation, unsupported
word tokens or blank lines. Single line wraps remain part of the text.
All offsets are original Unicode code points and end-exclusive.
Recognition does not run morphological analysis a second time.

This is a rule-based local recognizer, **not a dependency parser or
contextual morphological disambiguator**. It does not check whether a
sentence is grammatical, analyse arbitrary word orders, resolve ellipsis
or infer every semantic use of a modal/reflexive form. Candidates may be
wrong for homographs; absence of a match does not imply an error. Russian
grammar explanations are written in Russian regardless of target language.

## Integration and compatibility

- `/api/translate` returns the recognized constructions as
  `grammar_patterns` with `status: "candidate"` and
  `grammar_offset_encoding: "unicode_codepoint"`. The same source
  recognition is used for RU → EN, JA and KO.
- The Reader shows the exact source span, Russian name of the pattern and
  short explanation only with the grammar toggle enabled.
- Russian translation cache key suffix is now `:ru-nlp-v2:grammar-v1`
  to prevent old translation results without grammar data from being
  returned. The first request for a previously cached Russian text can
  therefore run the local translator again. Other language cache keys
  and word-meaning cache keys are unchanged.
- Previously imported books can be used without reimport because
  /translate analyses the requested source text again. Legacy tokens
  without structured analysis do not produce invented connections.
- No new dependencies, model downloads, database migration or config
  variables are needed.

## Verification

From backend:

```powershell
python -m pytest tests/test_russian_grammar.py -v
python -m pytest tests/ -q
```

From the project root after rebuilding API, worker and web:

```powershell
docker compose exec api python -c "from app import nlp; import json; text='Дети читали интересную книгу. Я буду читать. В большой комнате тихо. Он умывается. Нужно идти. Я бы не читал.'; print(json.dumps(nlp.get_source_module('ru').grammar(nlp.analyze('ru', text)), ensure_ascii=False, indent=2))"
```

In Reader translate the same paragraph from Russian into EN/JA/KO.
Check the construction names and exact spans, toggle grammar without
retranslating, and check that word meanings are still shown. The backend
tests exercise real local Russian morphology; translation provider and
browser API responses are mocked for deterministic integration tests.
