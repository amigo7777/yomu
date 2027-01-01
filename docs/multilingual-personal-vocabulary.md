# Stage 7.7 — Multilingual personal vocabulary

The Reader can save a word under any of the nine supported translation
pairs. The personal dictionary groups all saved target languages under a
single source lemma. Switching the Reader language changes the saved state
and highlighting for that target only, not for other saved languages.

## Storage

```mermaid
erDiagram
  USERS ||--o{ VOCAB_ITEMS : owns
  VOCAB_ITEMS ||--o{ VOCAB_TRANSLATIONS : has
  BOOKS o|--o{ VOCAB_TRANSLATIONS : context_from
  VOCAB_ITEMS {
    int id PK
    int user_id FK
    string lang
    string word
    text translation "legacy projection"
  }
  VOCAB_TRANSLATIONS {
    int item_id PK,FK
    string target_lang PK
    string translation_lang "actual language or null"
    string kind
    text translation
    string source
    string trust
    string surface
    string reading
    text context
    int book_id FK
    datetime created_at
  }
```

The existing unique `(user_id, lang, word)` key and legacy fields remain
unchanged. The child primary key is `(item_id, target_lang)`. Each saved
language has its own value, context and pronunciation metadata. A value
can be absent (null); a name pronunciation is explicitly tagged Russian
even when saved while English is selected. Grammatically explained articles
and particles are not automatically saved as lexical translations.

A same-target explicit save replaces that value, not other languages.
An empty lookup never overwrites an existing nonempty value, and an old
client cannot downgrade a value with explicit language metadata.
The parent row is locked during creation/update/deletion; conflict-safe
insertion handles simultaneous first saves in PostgreSQL. There is one saved
value string per target, not a separately editable list of senses; SRS and
flashcards remain in the learning stage.

## Automatic additive migration

Since stage 10.1 the initial Alembic revision creates missing tables,
and revision `0002_legacy_vocab` performs the idempotent backfill once
in a transaction, before API/worker startup. See [database migrations](database-migrations.md).
No existing column/constraint is dropped or modified and no dictionary data
is reimported. Existing item IDs, user IDs, text, readings, contexts, book
links and timestamps are preserved. For a legacy item the historical target
is English for Russian source, Russian otherwise; the *actual* language
of old text is unknown because it was not stored. It is labelled
`kind=legacy`, `translation_lang=null`, not silently relabelled or translated.
The UI shows the original text with a legacy warning. Such an item can be
removed and re-saved explicitly if the user wants a corrected language value.

Only parents with no children are eligible for the backfill. Removing a
single target does not restore it on restart; removing the last value
removes its parent. Deleting a book nulls the foreign key but preserves
the saved text and context. If migration fails, startup fails instead of
serving an incomplete dictionary. The existing parent translation remains a
compatibility projection for the historical target; it never receives a
new nondefault language value. A subsequent downgrade or mixed API versions
are not supported for writing the normalized values: old apps do not show
the new child values. Use API and web from the same revision.

## API

All endpoints require the existing bearer authentication and scope records
to the authenticated user. `POST /vocab` saves the selected word/value:

```json
{
  "lang": "ja",
  "word": "手",
  "surface": "手",
  "reading": "て",
  "target_lang": "en",
  "translation_lang": "en",
  "translation": "hand; arm",
  "kind": "word",
  "source": "dictionary",
  "trust": "dictionary",
  "context": "手を上げた。",
  "book_id": null
}
```

The response contains the original parent shape and `translations` (an
array of explicit language values). Older POST bodies omitting target_lang
are accepted as legacy default-target saves with unknown actual language.
No model inference occurs in this API. Source/trust are a snapshot of the
client's displayed card, not a new verification of linguistic correctness.
Explicit language pairs and pronunciation type are validated; references to
private/inaccessible or different-language books are rejected.

- `GET /vocab` — grouped list; optional `lang` and `target_lang` filters.
  With a target filter, only matching children are returned. The old
  top-level translation field always represents the historical target
  and is not the selected new value; clients read the array instead.
- `GET /vocab/keys?lang=ja` — lightweight `word,target_lang` pairs used
  for the Reader saved indicators.
- `GET /vocab/lemmas?lang=ja&target_lang=en` — selected target lemmas;
  omitting target retains the historical default.
- `DELETE /vocab/{id}/translations/{target_lang}` — delete one value.
- `DELETE /vocab/{id}` — delete the word and all its values.

## Reader and personal dictionary

Save from an open word card on any supported target. Only that displayed
value is saved, never a hidden supplemental gloss or stale response.
Pending saves are tracked per lemma and language. Name cards save the
Cyrillic reading explicitly, not a claimed English translation. The
personal dictionary labels the source tabs “Язык оригинала” and the target
filter “Язык перевода”. The target filter lists only supported pairs for the
selected source (all targets when all sources are selected). Changing source
preserves a compatible target or resets an incompatible one to all targets.
There is search by word/reading/meaning, separate context and book links, per-value deletion, and
confirmation before deleting an entire word.

## Upgrade and verification

From the repository root in PowerShell, back up PostgreSQL before updating
a database containing personal data (do not remove Docker volumes):

```powershell
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/yomu-before-vocab.dump'
docker compose cp db:/tmp/yomu-before-vocab.dump ./yomu-before-vocab.dump
docker compose up -d --build api worker web
docker compose logs --tail=80 api
```

The log reports `Personal vocabulary legacy values migrated: N`.
Subsequent restarts should report zero unless there are new orphaned
legacy parents. No new environment variable or model is required.

```powershell
docker compose exec api python -c "from app.db import engine; from sqlalchemy import inspect; print('vocab_translations' in inspect(engine).get_table_names())"
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT target_lang, kind, count(*) FROM vocab_translations GROUP BY target_lang, kind ORDER BY target_lang, kind;"'
cd backend
python -m pytest tests/test_multilingual_vocab.py -v
python -m pytest tests/ -q
```

The default unit suite runs relational/API tests against SQLite. An optional
PostgreSQL test run with `YOMU_TEST_VOCAB_POSTGRES_URL` set to a disposable
test database URL (SQLAlchemy postgresql+psycopg) creates/drops only a
randomly named test schema and also exercises concurrent first saves;
the concurrency test is skipped on SQLite. PostgreSQL 16.2 was used for
the isolated integration check; no new runtime dependency is needed.

Frontend: `npm test`, `npm run typecheck`, `npm run build` and
`npm run test:browser` with Playwright/Chromium as described in the test
file. Browser tests mock API responses.

Manual acceptance:
1. Before update, note existing saved words; afterward confirm their text,
   context and legacy warning remain. Restart API again, check no duplicates.
2. Select 手 in a Japanese book, save RU then switch to EN and save again.
   Return to RU: the card remains marked saved. The dictionary groups the
   two values under one word. If one target was already saved from before,
   simply save the other one.
3. Save a Russian word under EN, JA and KO. Verify three separate values
   and their contexts. Verify target/source filters and search.
4. Remove one of those values, then return to the Reader/reload. Only that
   target becomes available for saving again. Remove a whole word only
   after confirming. Check a second account cannot see the first account's
   saved values. Do not delete the user's actual saved words just to test;
   use a newly saved test term.
