// Reader offsets are Unicode code points, never DOM/JS UTF-16 indices.
import type {
  CodepointRange, ContextCandidate, ContextLookupIn, ContextLookupOut, ExpressionLookupIn, ExpressionLookupOut,
  ExpressionMatch, Lang, LookupCard, Para, TargetLang, Token, TranslateOut, VocabKey, VocabSave,
} from "./api";

export type ParagraphRange = CodepointRange & { pi: number };
export type SourceSelection = ParagraphRange & { kind: "word" | "phrase" };
export type TextRequest = { text: string; label: string; targetLang: TargetLang; origin: ParagraphRange | null };
export type SuggestedMatch = { span: CodepointRange & { text: string }; candidate: ContextCandidate | null };

const CLOSERS = /^[」』）)”"’]+$/;
export const cpLength = (text: string) => Array.from(text).length;
export const cpSlice = (text: string, start: number, end?: number) => Array.from(text).slice(start, end).join("");

export function validRange(text: string, range: CodepointRange): boolean {
  return Number.isInteger(range.start) && Number.isInteger(range.end) &&
    range.start >= 0 && range.start < range.end && range.end <= cpLength(text);
}

export function contains(outer: CodepointRange, inner: CodepointRange): boolean {
  return outer.start <= inner.start && inner.end <= outer.end;
}

export function tokenRanges(tokens: Token[]): CodepointRange[] {
  let pos = 0;
  return tokens.map((t) => {
    const start = pos;
    pos += cpLength(t.s);
    return { start, end: pos };
  });
}

function hasExactTokens(p: Para): boolean {
  return p.tokens.every((t) => t.s.length > 0) && p.tokens.map((t) => t.s).join("") === p.text;
}

export function wordSelection(p: Para, pi: number, ti: number): SourceSelection | null {
  if (!hasExactTokens(p) || p.tokens[ti]?.t !== "w") return null;
  const range = tokenRanges(p.tokens)[ti];
  if (range.end - range.start > 200) return null;
  return { ...range, pi, kind: "word" };
}

export function phraseSelection(p: Para, range: ParagraphRange): SourceSelection | null {
  if (!hasExactTokens(p) || !validRange(p.text, range) || range.end - range.start > 200) return null;
  const text = cpSlice(p.text, range.start, range.end);
  if (text !== text.trim() || /[\r\n]/.test(text)) return null;
  const boundariesStart = new Set<number>();
  const boundariesEnd = new Set<number>();
  const spans = tokenRanges(p.tokens);
  for (let i = 0; i < p.tokens.length; i++) {
    const tok = p.tokens[i], span = spans[i];
    if (tok.t === "w") {
      boundariesStart.add(span.start);
      boundariesEnd.add(span.end);
      if (tok.m?.length && tok.m.every((m) => m.f.length > 0) && tok.m.map((m) => m.f).join("") === tok.s) {
        let start = span.start;
        for (const part of tok.m) {
          boundariesStart.add(start);
          start += cpLength(part.f);
          boundariesEnd.add(start);
        }
      }
    } else if (span.start < range.end && range.start < span.end &&
               (tok.s.trim() !== "" || /[\r\n]/.test(tok.s))) {
      return null;
    }
  }
  return boundariesStart.has(range.start) && boundariesEnd.has(range.end)
    ? { ...range, kind: "phrase" } : null;
}

function endsSentence(t: Token, lang: Lang): boolean {
  return t.t === "x" && (lang === "ja" ? /[。！？!?]/ : /[.!?。]/).test(t.s);
}

function sentenceTokenBounds(tokens: Token[], ti: number, lang: Lang): [number, number] {
  let a = ti;
  while (a > 0 && !endsSentence(tokens[a - 1], lang)) a--;
  while (a < ti && tokens[a].t === "x" && CLOSERS.test(tokens[a].s.trim())) a++;
  let b = ti;
  while (b < tokens.length - 1 && !endsSentence(tokens[b], lang)) b++;
  while (b < tokens.length - 1 && tokens[b + 1].t === "x" && CLOSERS.test(tokens[b + 1].s.trim())) b++;
  return [a, b];
}

export function sentenceAt(p: Para, ti: number, lang: Lang): string {
  if (lang === "en" || lang === "ru") {
    const selection = wordSelection(p, p.idx, ti);
    return selection ? sentenceRequest(p, selection, lang, lang === "ru" ? "en" : "ru")?.text ?? "" : "";
  }
  const tokens = p.tokens;
  const [a, b] = sentenceTokenBounds(tokens, ti, lang);
  return tokens.slice(a, b + 1).map((t) => t.s).join("").trim();
}

// Normalize the exact selected interval, not a text search for its first occurrence.
export function rangeRequest(p: Para, range: ParagraphRange, label: string, targetLang: TargetLang): TextRequest | null {
  if (!validRange(p.text, range)) return null;
  const raw = cpSlice(p.text, range.start, range.end);
  const text = raw.trim();
  if (!text) return null;
  const start = range.start + cpLength(raw) - cpLength(raw.trimStart());
  return { text, label, targetLang, origin: { pi: range.pi, start, end: start + cpLength(text) } };
}

export function sentenceRequest(p: Para, selection: SourceSelection, lang: Lang, targetLang: TargetLang): TextRequest | null {
  if (!hasExactTokens(p) || !validRange(p.text, selection)) return null;
  if (lang === "en" || lang === "ru") {
    // Use the server segmenter, not punctuation heuristics (Dr., U.S., etc.).
    if (!p.sentences?.length) return null;
    let previous = 0;
    for (const [i, s] of p.sentences.entries()) {
      if (s.index !== i || !validRange(p.text, s) || s.start < previous ||
          cpSlice(p.text, previous, s.start).trim() || cpSlice(p.text, s.start, s.end) !== s.text ||
          s.text !== s.text.trim()) return null;
      previous = s.end;
    }
    if (cpSlice(p.text, previous).trim()) return null;
    const s = p.sentences.find(s => contains(s, selection));
    return s ? rangeRequest(p, { pi: selection.pi, start: s.start, end: s.end }, "Предложение", targetLang) : null;
  }
  const ranges = tokenRanges(p.tokens);
  const ti = ranges.findIndex((r) => r.start <= selection.start && selection.start < r.end);
  if (ti < 0) return null;
  const [a, b] = sentenceTokenBounds(p.tokens, ti, lang);
  const req = rangeRequest(p, { pi: selection.pi, start: ranges[a].start, end: ranges[b].end }, "Предложение", targetLang);
  return req?.origin && contains(req.origin, selection) ? req : null;
}

export function relativeSelection(req: TextRequest, p: Para, sel: SourceSelection): CodepointRange | null {
  const r = req.origin;
  if (!r || r.pi !== sel.pi || !validRange(p.text, r) || !validRange(p.text, sel) ||
      !contains(r, sel) || cpSlice(p.text, r.start, r.end) !== req.text) return null;
  return { start: sel.start - r.start, end: sel.end - r.start };
}

export function expressionInput(p: Para, selection: SourceSelection, lang: Lang,
                                targetLang: TargetLang): ExpressionLookupIn | null {
  // Prefer one server-bounded sentence. A legacy paragraph without sentence
  // metadata can still be checked in full if bounded and the token stream exact.
  const req = sentenceRequest(p, selection, lang, targetLang) ??
    (hasExactTokens(p) ? rangeRequest(p, { pi: selection.pi, start: 0, end: cpLength(p.text) },
                                     "Абзац", targetLang) : null);
  const range = req && relativeSelection(req, p, selection);
  if (!req || !range || cpLength(req.text) > 3000) return null;
  return { lang, target_lang: targetLang, text: req.text, source_start: range.start,
    source_end: range.end, offset_encoding: "unicode_codepoint" };
}

// Expression candidates must never attach to a stale range, a different
// target language, or an arbitrary occurrence of the same words.
export function validatedExpressions(text: string, lang: Lang, target: TargetLang,
                                     values: unknown, selection?: CodepointRange): ExpressionMatch[] {
  if (!Array.isArray(values)) return [];
  let previous = 0;
  for (const value of values) {
    if (!value || !validRange(text, value) || value.start < previous ||
        value.surface !== cpSlice(text, value.start, value.end) ||
        value.source_lang !== lang || value.gloss_lang !== target ||
        value.status !== "candidate" || value.source !== "yomu_expression_lexicon" ||
        !["idiom", "collocation", "phrasal_verb"].includes(value.kind) ||
        [value.id, value.canonical, value.gloss, value.version].some(v => typeof v !== "string" || !v.trim()) ||
        (selection && !contains(selection, value) && !contains(value, selection))) return [];
    previous = value.end;
  }
  return values as ExpressionMatch[];
}

export function expressionsForResponse(input: ExpressionLookupIn, output: ExpressionLookupOut): ExpressionMatch[] {
  if (!output || output.offset_encoding !== input.offset_encoding ||
      output.source_lang !== input.lang || output.target_lang !== input.target_lang ||
      output.source_start !== input.source_start || output.source_end !== input.source_end) return [];
  const selected = input.source_start !== null && input.source_end !== null
    ? { start: input.source_start, end: input.source_end } : undefined;
  return validatedExpressions(input.text, input.lang, input.target_lang, output.expressions, selected);
}

// The server echoes the language pair even for cached translations. Never
// label an old/mismatched response with the currently selected language.
// A returned pronunciation is Russian Cyrillic, not a lexical translation.
export function lookupMatchesLanguage(card: LookupCard, lang: Lang, target: TargetLang, surface: string): boolean {
  if (card.source_lang !== lang || card.target_lang !== target || card.title !== surface) return false;
  if (!card.translation) return card.translation_lang === null;
  return card.kind === "name" ? card.translation_lang === "ru"
    : card.kind === "word" && card.translation_lang === target;
}

// Save only the declared value of the current card, never an alternate
// dictionary gloss or grammar explanation.
export function canSaveLookup(card: LookupCard | null, lang: Lang, target: TargetLang, surface: string): boolean {
  return !!card && lookupMatchesLanguage(card, lang, target, surface) && card.kind !== "grammar";
}

export function vocabKey(word: string, target: TargetLang): string {
  return JSON.stringify([word, target]);
}

export function vocabSavedWords(keys: readonly VocabKey[], target: TargetLang): Set<string> {
  return new Set(keys.filter(k => k.target_lang === target).map(k => k.word));
}

export function makeVocabSave(card: LookupCard | null, lang: Lang, target: TargetLang,
                              token: Token, context: string, bookId: number): VocabSave | null {
  if (!card || card.kind === "grammar" || !canSaveLookup(card, lang, target, token.s)) return null;
  return {
    lang, target_lang: target, word: card.lemma || token.l || token.s, surface: token.s,
    reading: (card.reading ?? (lang === "ja" ? token.r : token.ro)) || null,
    translation: card.translation || null, translation_lang: card.translation_lang,
    kind: card.kind, source: card.source, trust: card.trust, context, book_id: bookId,
  };
}

export function translationMatchesLanguage(tr: TranslateOut, lang: Lang, targetLang: TargetLang): boolean {
  return tr?.source_lang === lang && tr.target_lang === targetLang && typeof tr.translation === "string";
}

function usableAlignment(tr: TranslateOut, lang: Lang, targetLang: TargetLang) {
  const a = tr.alignment;
  return a?.source_lang === lang && a.target_lang === targetLang &&
    a.offset_encoding === "unicode_codepoint" ? a : null;
}

export function makeContextInput(req: TextRequest, p: Para, sel: SourceSelection, lang: Lang, tr: TranslateOut): ContextLookupIn | null {
  const r = relativeSelection(req, p, sel);
  if ((req.targetLang === "ja" || req.targetLang === "ko") || !r || !translationMatchesLanguage(tr, lang, req.targetLang) || cpLength(req.text) > 1000 || r.end-r.start > 200 ||
      !tr.translation.trim() || cpLength(tr.translation) > 4000) return null;
  return {
    lang, text: req.text, source_start: r.start, source_end: r.end,
    source_kind: sel.kind, offset_encoding: "unicode_codepoint",
    translation: tr.translation, target_lang: req.targetLang,
    alignment: usableAlignment(tr, lang, req.targetLang), mode: "alignment",
  };
}

// A paragraph translation without sentence alignment is not safe context for a word
// in a multi-sentence paragraph. Reuse an existing exact sentence or aligned text.
export function reuseTranslation(current: TextRequest | null, tr: TranslateOut | null,
                                 sentence: TextRequest, p: Para, sel: SourceSelection, lang: Lang): boolean {
  if (!current?.origin || !sentence.origin || current.targetLang !== sentence.targetLang ||
      !contains(current.origin, sentence.origin) || !tr) return false;
  const input = makeContextInput(current, p, sel, lang, tr);
  if (!input) return false;
  return Boolean(input.alignment || (current.origin?.pi === sentence.origin?.pi &&
    current.origin?.start === sentence.origin?.start && current.origin?.end === sentence.origin?.end &&
    current.text === sentence.text));
}

export function responseMatchesInput(input: ContextLookupIn, result: ContextLookupOut): boolean {
  const c = result.context;
  const o = c?.occurrence;
  const range = { start: c?.source_start, end: c?.source_end };
  const target = c?.target;
  return result.offset_encoding === input.offset_encoding && result.mode === input.mode &&
    result.source_kind === input.source_kind && c?.source_lang === input.lang &&
    o?.start === input.source_start && o?.end === input.source_end &&
    o?.token?.s === cpSlice(input.text, input.source_start, input.source_end) &&
    validRange(input.text, range) && contains(range, o) &&
    c.source_text === cpSlice(input.text, range.start, range.end) &&
    (!target || (target.lang === input.target_lang && validRange(input.translation, target) &&
      target.text === cpSlice(input.translation, target.start, target.end)));
}

// Preserve raw dictionary/API evidence while hiding only explicit exclusions.
export function displayGloss(gloss: string, excluded: readonly string[] = []): string {
  return excluded.length
    ? gloss.split(";").map(v => v.trim()).filter(v => v && !excluded.includes(v)).join("; ")
    : gloss;
}

// Never infer a highlight from ranked_spans[0], lexical.suggested_index, or text.find().
export function suggestedMatch(input: ContextLookupIn, result: ContextLookupOut): SuggestedMatch | null {
  if (!responseMatchesInput(input, result) || result.status !== "suggested" ||
      result.word_alignment?.status !== "suggested") return null;
  const target = result.context.target;
  const span = result.word_alignment.suggested_span;
  if (!target || target.lang !== input.target_lang || target.scope !== "single_sentence" ||
      result.context.target_status !== "available" || !validRange(input.translation, target) ||
      target.text !== cpSlice(input.translation, target.start, target.end) ||
      !span || !validRange(input.translation, span) || !contains(target, span) ||
      span.text !== cpSlice(input.translation, span.start, span.end)) return null;
  const i = result.word_alignment.suggested_candidate_index;
  const assessment = input.source_kind === "word" && Number.isInteger(i) && i! >= 0
    ? result.lexical?.assessments?.[i!] : undefined;
  const raw = assessment?.candidate;
  const excluded = assessment?.excluded_alternatives ?? [];
  const candidate = raw && excluded.length
    ? { ...raw, gloss: displayGloss(raw.gloss, excluded) }
    : raw ?? null;
  return { span, candidate: candidate?.reading_match !== "mismatch" && candidate?.gloss ? candidate : null };
}

export function splitHighlight(text: string, range: CodepointRange | null): [string, string, string] {
  return range && validRange(text, range)
    ? [cpSlice(text, 0, range.start), cpSlice(text, range.start, range.end), cpSlice(text, range.end)]
    : [text, "", ""];
}

// Bounded, per-reader memory only. Transient errors/unresolved responses are retryable.
export class ContextCache {
  private entries = new Map<string, ContextLookupOut>();
  constructor(private readonly max = 24) {}
  get(input: ContextLookupIn): ContextLookupOut | undefined {
    const key = JSON.stringify(input);
    const value = this.entries.get(key);
    if (value) { this.entries.delete(key); this.entries.set(key, value); }
    return value;
  }
  put(input: ContextLookupIn, value: ContextLookupOut): void {
    if (!responseMatchesInput(input, value) ||
        !(suggestedMatch(input, value) || value.status === "ambiguous")) return;
    const key = JSON.stringify(input);
    this.entries.delete(key);
    this.entries.set(key, value);
    while (this.entries.size > this.max) this.entries.delete(this.entries.keys().next().value!);
  }
}
