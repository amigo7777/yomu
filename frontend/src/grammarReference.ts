import type { GrammarEntry, Lang } from "./api";

export function grammarUrl(lang: Lang, referenceId?: string): string {
  const params = new URLSearchParams({ lang });
  if (referenceId) params.set("entry", referenceId);
  return "/grammar?" + params.toString();
}

export function resolveGrammarEntry(entries: GrammarEntry[], id: string | null): GrammarEntry | undefined {
  if (!id) return undefined;
  return entries.find(e => e.reference_id === id) ??
    (id.startsWith("pattern:") ? entries.find(e => e.pattern_ids.includes(id.slice(8))) : undefined);
}

const normalize = (value: string) => value.normalize("NFKC").toLocaleLowerCase();

export function filterGrammar(entries: GrammarEntry[], query: string, kind: string, level: string): GrammarEntry[] {
  const terms = normalize(query.trim()).split(/\s+/).map(term => term.replace(/^[〜~]+/, "")).filter(Boolean);
  return entries.filter(entry => {
    if (kind && entry.kind !== kind || level && (entry.level ?? "none") !== level) return false;
    const search = normalize([entry.title, entry.explanation, ...entry.aliases,
      ...entry.examples.flatMap(ex => [ex.src, ex.ru])].join(" "));
    return terms.every(term => search.includes(term));
  });
}
