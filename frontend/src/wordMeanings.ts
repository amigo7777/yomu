import type { Lang, TargetLang, WordInfo, WordMeaningsOut } from "./api";

// Cached translations and a fresh analyzer may disagree. Never attach a
// gloss by index if the entire requested page is inconsistent.
export function validMeaningsPage(out: WordMeaningsOut, words: WordInfo[], lang: Lang,
                                  target: TargetLang, offset: number): boolean {
  if (!out || out.source_lang !== lang || out.target_lang !== target ||
      out.offset !== offset || out.total !== words.length || !Array.isArray(out.words) ||
      out.words.length !== Math.min(32, words.length - offset) ||
      out.next_offset !== (offset + out.words.length < words.length ? offset + out.words.length : null)) return false;
  return out.words.every((entry, i) => {
    const word = words[offset + i];
    return !!word && entry.index === offset + i && entry.surface === word.surface &&
      entry.lemma === word.lemma &&
      (entry.kind === "unavailable" ? entry.text === null && entry.lang === null :
       typeof entry.text === "string" && entry.text.length > 0 &&
       (entry.kind === "grammar" ? entry.lang === "ru" : entry.lang === target) &&
       ["grammar", "name", "context", "dictionary", "auto"].includes(entry.kind));
  });
}
