# Stage 7.2 — English–Russian and Russian–English dictionaries

## Source and attribution

Use the two independent WikDict TEI P5 "no-infl" exports (not an automatically
reversed dictionary). WikDict is created from Wiktionary via DBnary. The
downloaded edition 2026.12.07 declares Creative Commons Attribution-ShareAlike
4.0 International in each TEI header.

- [WikDict](https://www.wikdict.com/)
- [English to Russian TEI](https://download.wikdict.com/dictionaries/tei/no-infl/eng-rus.tei)
- [Russian to English TEI](https://download.wikdict.com/dictionaries/tei/no-infl/rus-eng.tei)
- [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)
- [DBnary](https://kaiko.getalp.org/about-dbnary/)
- Wiktionary contributors (see each source-language word's Wiktionary page
  history) and Karl Bartel (WikDict), as credited in the TEI headers.

The application imports the declared attribution and source/license links and
exposes enabled native datasets in Reader → «Источники словарных данных».
Normalization changes the representation, not the license of the source data.
CC BY-SA permits commercial reuse subject to its conditions, including
attribution and ShareAlike for distributed adaptations of the dictionary
data. Retain the source files, exact edition, licensing and notices when
redistributing data. The importer checks the declared license field, not legal
provenance/authenticity. A broader licensing audit remains necessary before a
commercial deployment. The data files are not included in this repository or
downloaded on server startup.

## Install on Windows / Docker

From the repository root, after switching to this branch or merging it:

```powershell
docker compose up -d --build api worker web
$dir = Join-Path $env:TEMP "yomu-wikdict"
New-Item -ItemType Directory -Force $dir | Out-Null
Invoke-WebRequest -Uri "https://download.wikdict.com/dictionaries/tei/no-infl/eng-rus.tei" -OutFile "$dir\eng-rus.tei"
Invoke-WebRequest -Uri "https://download.wikdict.com/dictionaries/tei/no-infl/rus-eng.tei" -OutFile "$dir\rus-eng.tei"
docker compose cp "$dir\eng-rus.tei" api:/tmp/eng-rus.tei
docker compose cp "$dir\rus-eng.tei" api:/tmp/rus-eng.tei
docker compose exec api python -m scripts.import_wikdict /tmp/eng-rus.tei --pair en-ru --validate-only
docker compose exec api python -m scripts.import_wikdict /tmp/rus-eng.tei --pair ru-en --validate-only
docker compose exec api python -m scripts.import_wikdict /tmp/eng-rus.tei --pair en-ru
docker compose exec api python -m scripts.import_wikdict /tmp/rus-eng.tei --pair ru-en
```

As a reference, for the 2026.12.07 edition:

| Pair | Lexemes (entry records, not unique spellings) | Senses | Glosses |
| --- | ---: | ---: | ---: |
| en-ru | 64,670 | 82,887 | 148,308 |
| ru-en | 42,779 | 49,634 | 83,211 |

Counts in later editions can change. No new .env variables or model downloads.
The stage 7.1 tables must already exist (API startup creates missing tables).
Import is explicit, streams the file and inserts bounded batches in one
transaction per pair. A failed parse or insert rolls back that pair. No
legacy records are reimported, deleted, or replaced. Reimport of an existing
edition is rejected. For a *different* edition of the same pair, explicitly
pass `--replace-active` to import and disable older revisions atomically,
keeping their data for recovery. Do not run imports for the same pair
concurrently. Exact entry IDs are generated from source-file ordinal and
are meaningful only within that edition. Run imports offline from trusted
local files, never arbitrary XML supplied by Reader users.

## Verify

```powershell
docker compose exec api python -m scripts.evaluate_dictionary_candidates --lang en --text "I read a book." --lemma book
docker compose exec api python -m scripts.evaluate_dictionary_candidates --lang en --text "They book a room." --lemma book
docker compose exec api python -m scripts.evaluate_dictionary_candidates --lang ru --text "Я читаю книгу." --lemma книга
```

Look for `source: lexicon`, the respective `dataset_key`, `dataset_version`,
`sense_id`, `sense_pos` and `gloss_ids`. On an English book, click *book* in
noun and verb contexts; on a Russian book, click *книгу*. Word cards and the
paragraph gloss endpoint use these dictionary values before automatic word
translation. English articles still use grammar rules. The reader's source
list gives the source/edition/license for the imported data.

## Boundaries

- Each source-declared sense preserves its translation alternatives as
  distinct gloss rows; source definitions in nested senses are notes.
  No artificial sense alignment, proficiency levels, or reverse entries.
- Known incompatible POS tags are excluded only for this dataset and known
  English/Russian analyzer POS. Unknown tags remain candidates; Russian
  primary morphology can be ambiguous, and POS is not semantic evidence.
- Display prefers lemma and source sense order (not a frequency estimate);
  the card previews the first sense and lists additional senses separately.
  Russian stress marks are preserved in dictionary values but ignored in lexical
  matching, with original target offsets preserved.
  Missing entries/compatible meanings retain existing fallbacks. Dictionary
  coverage and accuracy are not exhaustive.
- No changes to sentence/paragraph translation models or existing Japanese
  and Korean dictionaries. Card language selection remains stage 7.6.
  Improved multilingual WSD and recognition of multiword idioms are 7.4/7.5.
