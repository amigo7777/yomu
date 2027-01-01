# Stage 7.1 — Multilingual Dictionary System: storage and compatibility

## Why a new schema?

`dict_entries.glosses` currently holds language-specific lists of strings.
`enrichments.ru` holds separate generated/reviewed Russian values. Neither
storage contract tells us which two strings in different languages denote
one and the same sense. In particular, equal list positions are not evidence
of sense alignment. The already working dictionaries and level lists are
retained unchanged; they are not automatically copied or deleted.

## Normalized model

```mermaid
erDiagram
    dictionary_datasets ||--o{ dictionary_lexemes : contains
    dictionary_lexemes ||--o{ dictionary_senses : has
    dictionary_senses ||--o{ dictionary_glosses : expressed_as
```

| Table | Responsibility | Identity |
| --- | --- | --- |
| `dictionary_datasets` | Dataset revision, declared license, source/license links, attribution, enabled flag | key + version |
| `dictionary_lexemes` | One source-language spelling with optional reading and proficiency metadata | dataset_id + external_id |
| `dictionary_senses` | Source-declared meaning, ordered within entry, optional POS and usage note | lexeme_id + position |
| `dictionary_glosses` | Individual gloss in an explicitly specified language | sense_id + lang + position |

A native entry can be a word or a phrase. Importers must give separate external
IDs to distinct spellings/readings; nothing automatically merges homographs.
For source dictionaries that do not supply sense alignment, import each
independent group as its own sense. Never attach a translation to another
sense just because its ordinal position matches. The model accepts lowercase
2/3-letter language codes independently of the current translation-pair registry.
Regional language tags and richer form/reading restrictions can be added in
subsequent source-specific importers. Entry POS is not inferred; POS is optional
on the source sense. Only an explicit imported level is stored, not estimated.

Only native source-declared lexical data is written to these four tables in
stage 7.1. Generated enrichment remains in the existing reviewed/auto/rejected
workflow. Each dataset revision includes declared license and attribution;
this is not legal clearance or automatic license verification. For a dataset
whose usage rights are not yet checked, explicitly import with `enabled: false`
(or do not import it). Existing dictionaries have no verified per-row dataset
revision and are not given fabricated attribution or sense IDs. A source/license
inventory for actual new datasets is part of stages 7.2–7.3.

## Read compatibility

- Since stage 10.1 Alembic creates missing tables and validates existing ones
  before API startup. No changes to existing dictionary rows or columns.
  See [database migrations](database-migrations.md).
- `DictionaryCandidateGenerator.generate_many` performs the two existing indexed
  reads plus one joined read of enabled native datasets, independent of the
  number of words in a page. An empty set of eligible tokens performs no reads.
- Native glosses are joined with semicolons only within the same explicit sense
  and gloss language. Existing WSD still scores a *gloss candidate*, not a sense.
  Identical gloss text can be deduplicated but all its source/sense origins are
  retained. New optional origin fields include dataset key/version, external
  entry ID, database sense/gloss IDs, source sense position and POS. Legacy
  origins keep their old IDs and have no source-declared sense ID.
- `/lookup/context` and `/lookup/meanings` include native candidates alongside
  legacy candidates. They use the existing WSD/ranking behavior, including
  abstention on weak/ambiguous evidence. No extra inference model or cache-key
  change. Native dictionary results remain `dictionary` trust/kind for Reader.
- `/lookup` prefers compatible native glosses when they exist for the **current
  card language** (EN for RU source, RU for other source languages), with the
  same entry-card shape plus native provenance. If there are no compatible
  native glosses in that language, it falls back to the original legacy card
  and then its existing enrichment/MT path. Grammar and name handling stay
  ahead of lexical lookup. The full candidate path still includes legacy data.
- Display/export language selection, actual multilingual sense disambiguation,
  idiom detection and personal vocabulary redesign are later tasks. Imported
  phrase entries can be stored but are not automatically discovered in text.
  Paragraph level annotations still use the existing level lists.

## Import contract (small snapshots)

`python -m scripts.import_lexicon FILE --validate-only` validates input without
opening a DB connection or writing rows. Without `--validate-only`, the CLI
commits one new version in a single transaction. It rejects duplicate external
IDs within a revision and refuses to replace an existing `(key, version)`.
Foreign keys and uniqueness constraints enforce identities at the DB level.
A failed import is rolled back. Existing revisions are not modified; if several
revisions are enabled they are all searched. Bulk import and version activation
policies for large external dictionaries belong to later source-specific work.

Example file (illustrative data only, not a distributed dictionary):

```json
{
  "dataset": {
    "key": "example-ja", "version": "1", "title": "Example entries",
    "license_name": "Example only", "attribution": "Local example",
    "enabled": false
  },
  "entries": [
    {
      "external_id": "te-1", "lang": "ja", "headword": "手", "reading": "て",
      "senses": [
        {"pos": "noun", "glosses": [{"lang": "en", "text": "hand"}, {"lang": "ru", "text": "рука"}]},
        {"pos": "noun", "glosses": [{"lang": "en", "text": "way"}, {"lang": "ru", "text": "способ"}]}
      ]
    }
  ]
}
```

Stage 7.1 does not require the user to import this sample or any new dataset.
No external dictionary files are bundled. Full-scale importers for English and
Russian are the next milestone; Japanese/Korean expansion follows separately.

## Verification

```powershell
cd backend
python -m pytest tests/test_multilingual_lexicon.py -v
python -m pytest tests/ -q
```

From the repository root, rebuild `api worker`. Inspect available candidates
without loading a translation model:

```powershell
docker compose exec api python -m scripts.evaluate_dictionary_candidates --lang ja --text "手を上げた。" --lemma "手"
```

Until a new dataset is imported, the result must still use legacy `dictionary`
and/or `enrichment` origins. `sense_id` is null for those old records.

Check the four new tables (read-only query):

```powershell
docker compose exec api python -c "from app.db import engine; from sqlalchemy import inspect; print([t for t in inspect(engine).get_table_names() if t.startswith('dictionary_')])"
```

No `.env` variables, new Python libraries, cache invalidation or book reimport.
Automated tests use SQLite (portable copies of legacy JSONB columns), compile
native DDL for PostgreSQL, exercise real lookup/grammatical tokens and validate
context-response serialization. A running PostgreSQL/Docker instance is required
for the final deployment smoke test; tests do not establish large-import speed.
