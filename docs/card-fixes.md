# Word card correctness — Korean names and English articles

- Korean names use the analyzer's name lemma rather than an attached
  grammatical particle. Established spellings (including Расёмон and Сеул)
  take precedence; other Hangul names receive an approximate Cyrillic
  rendering. The rules are a reading aid, not a complete phonological
  implementation of Korean practical transcription. Mixed-script names
  without an established spelling fall back to the available romanization.
- Name labels already shown as the token's part of speech are not repeated.
- English `a`, `an`, and `the` in DET use curated, local grammar entries
  before dictionary/MT lookup, regardless of earlier word cache contents.
  Other uses of those letter sequences are not silently reclassified.
  The contextual dictionary candidate generator also excludes articles.
- No migration, environment variable, dependency or translation-model
  change is required.

Reference for the practical Korean transcription conventions:
L. R. Kontsevich, *Мир «Хунмин чонъыма»* (2013); the implementation is
deliberately limited and labels unverified readings accordingly.
