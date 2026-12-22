# Stage 7.3 — Japanese and Korean dictionary expansion

## Sources

- Japanese → Russian: [WikDict](https://www.wikdict.com/page/download), [TEI export](https://download.wikdict.com/dictionaries/tei/no-infl/jpn-rus.tei), edition 2026.12.07 declares CC BY-SA 4.0. Wiktionary contributors and Karl Bartel (WikDict via DBnary) are credited in the TEI metadata.
- Korean → Russian and English: [Korean Basic Dictionary (KRDict)](https://krdict.korean.go.kr/rus), National Institute of Korean Language (국립국어원). [Official full download](https://krdict.korean.go.kr/download/downloadPopup); choose **XML 전체 내려받기** (download all XML). [Text copyright policy](https://krdict.korean.go.kr/eng/kboardPolicy/copyRightTermsInfo?nation=eng) states Creative Commons Attribution–ShareAlike and commercial text reuse subject to attribution and ShareAlike. The importer records the source's policy URL, not an assumed license version. No audio, images, multimedia links, example sentences or source data files are bundled. Keep source attribution and license notices and review applicable distribution terms before a commercial release.

Both datasets are explicit offline imports, not runtime web calls. No
additional model, API key, or .env setting is required. Earlier JMdict,
JMnedict, KANJIDIC, level lists, enrichments, and EN/RU WikDict data are left
unchanged.

## Download and import (Windows / Docker)

After switching to the PR branch or updating main:

```powershell
docker compose up -d --build api worker web
$dir = Join-Path $env:TEMP "yomu-east-asian"
New-Item -ItemType Directory -Force $dir | Out-Null
Invoke-WebRequest -Uri "https://download.wikdict.com/dictionaries/tei/no-infl/jpn-rus.tei" -OutFile "$dir\jpn-rus.tei"
```

Download the official KRDict XML ZIP from the popup and save it as
`$dir\krdict.zip`. For the December 2026 release, the XML button used
`https://krdict.korean.go.kr/dicBatchDownload?seq=225`; the identifier can
change, so prefer the current download page. The tested archive was about
61 MiB and contained 11 XML members. Do not unpack it: the importer streams
members from the ZIP without extracting their paths or resolving remote DTDs.

```powershell
docker compose cp "$dir\jpn-rus.tei" api:/tmp/jpn-rus.tei
docker compose cp "$dir\krdict.zip" api:/tmp/krdict.zip
docker compose exec api python -m scripts.import_wikdict /tmp/jpn-rus.tei --pair ja-ru --validate-only
docker compose exec api python -m scripts.import_krdict /tmp/krdict.zip --validate-only
docker compose exec api python -m scripts.import_wikdict /tmp/jpn-rus.tei --pair ja-ru
docker compose exec api python -m scripts.import_krdict /tmp/krdict.zip
```

Both imports use the same normalized tables and bounded bulk writer
with one caller-owned transaction per dataset. Duplicate revisions are
rejected; for a different version use `--replace-active` explicitly to
disable old revisions only on successful import. Do not import the same
dataset concurrently. An archive with mixed creation dates, invalid source
language, malformed XML or duplicate included word IDs is rejected.
KRDict version is the date in its XML metadata, not the download date.

### Actual counts (tested December 2026 sources)

| Dataset | Edition | Source entries | Imported word/entry records | Imported senses | Gloss rows |
|---|---|---:|---:|---:|---:|
| wikdict-ja-ru | 2026.12.07 | 7,407 | 7,407 | 7,615 | 11,788 |
| krdict-ko | 2026-12-19 | 56,555 | 49,848 | 69,150 | 127,062 |

KRDict imports Korean word entries only; 5,000 phrase/proverb/grammar
records are skipped for now, and 1,707 words without supported lexical
equivalents are skipped. A sense with an available English equivalent but no
Russian equivalent stays English-only. Explicit "(нет эквивалента)" and
"(no equivalent expression)" placeholders are not lexical values. KRDict
gloss rows contain 58,221 Russian and 68,841 English equivalents. One row
can contain a source list of alternatives, and these are not counts of
unique spellings or guaranteed correct translations. Multiple source senses
and homonyms retain distinct database identities. KRDict uses original word
IDs, with source sense number, source Korean definition and vocabulary band
in the sense note. The English and Russian equivalents of one source sense
are linked only when KRDict explicitly groups them in that sense.

## Lookup and verification

```powershell
docker compose exec api python -m scripts.evaluate_dictionary_candidates --lang ja --text "学校で本を読んだ。" --lemma 学校
docker compose exec api python -m scripts.evaluate_dictionary_candidates --lang ja --text "学校で本を読んだ。" --lemma 本
docker compose exec api python -m scripts.evaluate_dictionary_candidates --lang ko --text "학교에서 책을 읽었다." --lemma 학교
docker compose exec api python -m scripts.evaluate_dictionary_candidates --lang ko --text "학교에서 책을 읽었다." --lemma 읽다
docker compose exec api python -m scripts.evaluate_dictionary_candidates --lang ko --text "나는 밥을 먹었다." --lemma 먹다
docker compose exec api python -m scripts.evaluate_dictionary_candidates --lang ko --text "나는 공부했다." --lemma 공부하다
```

Look for `dataset_key: wikdict-ja-ru` or `krdict-ko`, explicit sense POS and
source provenance; all matching candidates are returned, not a single
context-selected translation. For KRDict, the source vocabulary category
(`source_vocabulary_level`) is also exposed, if present. In the Reader
verify example word cards and paragraph glosses:

- 学校 → школа; училище; 本 → книга (WikDict, when no compatible Russian
  JMdict/level dictionary sense exists).
- 학교에서 → школа; 책을 → книга; 읽었다 → читать.
- 먹었다 → есть; кушать as a dictionary preview; the advanced homonym
  "оглохнуть" remains available for context-sensitive analysis.
- 공부했다 → учиться; обучаться; изучать; заниматься. Kiwi's explicit
  derivational XSV/XSA suffix is used to match the corresponding verb or
  adjective even when its initial morpheme is a noun.
- Existing reading-compatible Japanese Russian senses take precedence over
  WikDict spellings without explicit readings; legacy JLPT/TOPIK metadata
  is retained only when compatible. Previously available compatible Japanese
  English meanings remain separate, not falsely attached to a new Russian sense.
- KRDict's beginner/intermediate/advanced vocabulary categories provide a
  **display prior**, not semantic disambiguation or TOPIK exam level.
- Grammar, proper names, legacy fallbacks, and sentence/paragraph translation
  follow the existing pipeline. Reader displays the relevant dictionary
  attribution and source links.

Stage 7.4 addresses richer multilingual semantic disambiguation; 7.5 covers
phrase recognition. JA WikDict has limited coverage and no reading data;
do not infer readings, cross-source sense links, or missing translations.
