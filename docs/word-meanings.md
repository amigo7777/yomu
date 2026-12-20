# Word meanings in Reader

The grammar panel now obtains a separate authenticated `POST /api/lookup/meanings`
response after the sentence, paragraph or selected-text translation is displayed.
It is requested only when grammar is visible. The endpoint does not alter
the translation or its existing cache.

## Resolution order

1. Local grammar rules (English articles, JA/KO function words) and name
   readings. A grammar description remains in Russian, even for an English,
   Japanese or Korean target. Name renderings are labelled as readings.
2. Existing dictionary candidates, with incompatible Japanese readings
   excluded from dictionary fallback. RU/EN lexical WSD can suggest an
   exact contextual occurrence only when the existing context rules allow
   a single source sentence (including validated sentence alignment).
3. Compatible target-language dictionary/enrichment glosses, displayed as
   alternatives rather than a selected contextual sense.
4. Unknown lexical lemmas can receive an **automatic isolated-word gloss**
   from the configured local MADLAD or NLLB translator. No Claude calls.
   The new batch method uses a padded input array, proper target codes
   and a bounded generation length. At most eight words per generation,
   deduplicated and cached by source, target, lemma and model identity.
   Empty, clearly repetitive or wrong-script results are discarded.
   This filter is not a guarantee of correct meaning.

Only one optional model page runs per API process at a time; a busy page keeps available glosses and can be retried.
Pages contain 32 successive word occurrences. The first page is automatic;
longer text offers a button to load the next page. Exact source/target
languages, word count, page index, surfaces and lemmas are checked before
displaying entries. The old panel stays usable if the optional endpoint or
model fails. Language switching cancels the previous UI request and removes
its stale glosses; cancellation does not guarantee interruption of inference
already running on the server.

Contextual suggestions are explicitly tentative. Full semantic/word-span
alignment remains on user demand (the existing "Сопоставить" action).
There are no new downloads, database migrations, or environment parameters.
The personal vocabulary and its fixed gloss-language contract are unchanged.

## Smoke test

Rebuild API, worker and web. Open a Japanese, Korean or English paragraph
in Reader. Enable «Грамматический разбор», verify meanings under words,
switch the translation language, and verify that lexical glosses follow
that language. Check function words, proper names, missing dictionary
entries, long paragraphs and the retry behavior. Existing translation
should appear before this optional work completes.

Actual quality and runtime of isolated-word batch inference depend on the
locally installed model and available hardware. The automated tests mock
model generation but execute real tokenizers, dictionary/WSD logic and the
browser behavior.
