export type Lang = "ja" | "ko" | "en" | "ru";
export type TargetLang = "ru" | "en" | "ja" | "ko";
export const TARGET_LANGS: Record<Lang, readonly TargetLang[]> = { ja: ["ru", "en"], ko: ["ru", "en"], en: ["ru", "ja"], ru: ["en", "ja", "ko"] };
export const TARGET_LANG_NAME: Record<TargetLang, string> = { ru: "Русский", en: "Английский", ja: "Японский", ko: "Корейский" };
export type Morph = {
  f: string; p: string; d: string; l?: string;
  // English analyzer only; head is an original Unicode code-point offset.
  tag?: string; dep?: string; head?: number;
  // Russian analyzer only: structured dictionary morphology, not syntax.
  features?: Record<string, string>;
  alternatives?: { p: string; l: string; features: Record<string, string> }[];
};
export type Token = {
  s: string;
  t: "w" | "x";
  l?: string;
  r?: string;
  ro?: string;
  p?: string;
  pl?: string;
  n?: string;
  m?: Morph[];
};
export type Para = { idx: number; text: string; tokens: Token[]; sentences?: SentenceSegment[] };
export type Book = {
  id: number;
  title: string;
  lang: Lang;
  visibility: "private" | "unlisted" | "public";
  status: "pending" | "processing" | "ready" | "failed";
  error: string | null;
  paragraphs_count: number;
  is_owner: boolean;
  created_at: string;
};
export type DifficultyReport = {
  id: number; title: string; lang: Lang; total_paragraphs: number;
  sampled_paragraphs: number; requested_paragraphs: number;
  word_tokens: number; content_tokens: number; unique_lemmas: number;
  level_counts: Record<string, number>; levelled_tokens: number; unlevelled_tokens: number;
  lexical_estimate: string | null; sentences: number; mean_sentence_words: number | null;
  grammar_paragraphs: number; grammar_words: number; grammar_candidates: number | null;
  grammar_types: Record<string, number>; grammar_per_100_words: number | null;
  saved_tokens: number; review_tokens: number; review_coverage: number | null;
};
export type DifficultyRecommendations = {
  lang: Lang; considered: number; limit: number; insufficient: number;
  has_review_evidence: boolean; books: DifficultyReport[];
};
export type WordInfo = {
  surface: string;
  lemma: string;
  reading: string;
  romanization: string;
  pos: string;
  level: string | null;
  parts: { form: string; label: string }[];
};
export type CodepointRange = { start: number; end: number };
export type SentenceSegment = CodepointRange & { index: number; text: string };
export type SentenceAlignment = {
  source_lang: Lang;
  target_lang: TargetLang;
  offset_encoding: "unicode_codepoint";
  source_segments: SentenceSegment[];
  target_segments: SentenceSegment[];
  units: {
    source_indices: number[];
    target_indices: number[];
    source_start: number | null;
    source_end: number | null;
    target_start: number | null;
    target_end: number | null;
    alignment_type: string;
    status: "matched" | "possible_addition" | "possible_omission";
  }[];
};
export type TranslateOut = {
  source_lang: Lang;
  target_lang: TargetLang;
  translation: string;
  source: string;
  level: string | null;
  notes: { pattern: string; explanation: string }[];
  tip: string;
  explained: boolean;
  words: WordInfo[];
  grammar_patterns?: { id: string; pattern: string; surface: string; start: number; end: number; meaning: string; status: "candidate" }[];
  alignment?: SentenceAlignment | null;
};
export type WordMeaning = {
  index: number;
  surface: string;
  lemma: string;
  text: string | null;
  lang: TargetLang | null;
  kind: "grammar" | "name" | "context" | "dictionary" | "auto" | "unavailable";
  source: string | null;
};
export type WordMeaningsIn = {
  lang: Lang; target_lang: TargetLang; text: string; translation: string;
  alignment: SentenceAlignment | null; offset: number;
};
export type WordMeaningsOut = {
  source_lang: Lang; target_lang: TargetLang; offset: number; total: number;
  next_offset: number | null; words: WordMeaning[]; expressions?: ExpressionMatch[];
};
export type ExpressionMatch = CodepointRange & {
  id: string; source_lang: Lang; canonical: string; surface: string;
  kind: "idiom" | "collocation" | "phrasal_verb"; gloss_lang: TargetLang; gloss: string;
  status: "candidate"; source: "yomu_expression_lexicon"; version: string;
};
export type ExpressionLookupIn = {
  lang: Lang; target_lang: TargetLang; text: string;
  source_start: number | null; source_end: number | null;
  offset_encoding: "unicode_codepoint";
};
export type ExpressionLookupOut = {
  source_lang: Lang; target_lang: TargetLang; source_start: number | null;
  source_end: number | null; offset_encoding: "unicode_codepoint"; expressions: ExpressionMatch[];
};
export type ContextLookupIn = {
  lang: Lang;
  text: string;
  source_start: number;
  source_end: number;
  source_kind: "word" | "phrase";
  offset_encoding: "unicode_codepoint";
  translation: string;
  target_lang: Exclude<TargetLang, "ja" | "ko">;
  alignment: SentenceAlignment | null;
  mode: "alignment";
};
export type ContextCandidate = {
  gloss: string;
  gloss_lang: string;
  reading_match: "match" | "mismatch" | "unknown";
};
export type ContextLookupOut = {
  offset_encoding: "unicode_codepoint";
  source_kind: "word" | "phrase";
  mode: "lexical" | "semantic" | "alignment";
  status: string;
  reason: string;
  expressions?: ExpressionMatch[];
  context: {
    source_lang: Lang;
    source_text: string;
    source_start: number;
    source_end: number;
    occurrence: CodepointRange & { token: Token };
    target_status: string;
    target: (CodepointRange & { lang: string; text: string; scope: string; provenance: string }) | null;
  };
  lexical: { assessments: { candidate: ContextCandidate; excluded_alternatives?: string[] }[] };
  word_alignment: {
    status: string;
    reason: string;
    suggested_span: (CodepointRange & { text: string; word_count: number }) | null;
    suggested_candidate_index: number | null;
    candidate_reason: string | null;
    margin: number | null;
  } | null;
};
export type GrammarView = {
  reference_id?: string;
  title: string;
  explanation: string;
  examples: { src: string; ru: string }[];
  level: string | null;
  kind: string;
};
export type GrammarEntry = GrammarView & {
  reference_id: string;
  aliases: string[];
  pattern_ids: string[];
  source: string;
  review_status: string;
  forms?: { label: string; plain: string; polite: string }[] | null;
};
export type GrammarCatalog = { lang: Lang; explanation_lang: "ru"; entries: GrammarEntry[] };
export type KanjiView = {
  literal: string;
  meanings_en: string[];
  meanings_ru: string[];
  on: string[];
  kun: string[];
  strokes: number | null;
};
export type DictionarySource = {
  key: string;
  version: string;
  title: string;
  source_url: string | null;
  license_name: string;
  license_url: string | null;
  attribution: string;
};
export type LookupCard = {
  kind: "word" | "grammar" | "name";
  source: string | null;
  trust: "curated" | "dictionary" | "auto";
  title: string;
  lemma: string;
  reading: string | null;
  romanization: string | null;
  pos: string | null;
  translation: string | null;
  source_lang: Lang;
  target_lang: TargetLang;
  translation_lang: TargetLang | null;
  supplemental_glosses: { lang: TargetLang; values: string[]; dataset_keys: string[] }[];
  supplemental_en?: string[];
  level: string | null;
  grammar: GrammarView | null;
  name: {
    kinds: string[];
    translit: string | null;
    alternatives: { reading: string; translit: string }[];
    guessed: boolean;
  } | null;
  entries: { headword: string; reading: string | null; en: string[]; ru: string[]; level: string | null; dataset_key?: string; dataset_version?: string; glosses?: Partial<Record<TargetLang, string[]>>; excluded_alternatives?: string[] }[];
  parts: { form: string; label: string; kb: GrammarView | null }[];
  kanji: KanjiView[];
  notice: string | null;
};
export type VocabTranslation = {
  target_lang: TargetLang;
  translation_lang: TargetLang | null;
  kind: "word" | "name" | "legacy";
  translation: string | null;
  source: string | null;
  trust: LookupCard["trust"] | null;
  surface: string;
  reading: string | null;
  context: string | null;
  book_id: number | null;
  created_at: string;
};
export type VocabItem = {
  id: number;
  lang: Lang;
  word: string;
  surface: string;
  reading: string | null;
  translation: string | null; // Legacy default-target projection only
  context: string | null;
  book_id: number | null;
  created_at: string;
  translations: VocabTranslation[];
};
export type VocabKey = { word: string; target_lang: TargetLang };
export type VocabSave = Omit<VocabTranslation, "created_at" | "kind"> & {
  lang: Lang; word: string; kind: "word" | "name";
};

export type StudyRating = "again" | "hard" | "good" | "easy";
export type StudyCard = {
  item_id: number; lang: Lang; target_lang: TargetLang;
  word: string; surface: string; reading: string | null; translation: string;
  context: string | null; book_id: number | null; trust: VocabTranslation["trust"];
  due_at: string; is_new: boolean; review_token: string;
};
export type StudyQueue = {
  total: number; due_count: number; next_due_at: string | null; card: StudyCard | null;
};

export type AdaptivePlan = {
  lang: Lang; target_lang: TargetLang; local_date: string; goal: number;
  answers_today: number; new_today: number; repeat_attempts: number; recalled: number;
  due_reviews: number; due_new: number;
  pace: "cautious" | "consolidate" | "steady" | "expand";
  action: "review" | "new" | "goal_met" | "new_limit" | "nothing_due" | "empty";
  new_daily_limit: number; planned_reviews: number; planned_new: number; remaining_answers: number;
  queue: StudyQueue; reading: {id: number; title: string; paragraph: number; total: number} | null;
};

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let token: string | null = localStorage.getItem("token");
let onUnauthorized: () => void = () => {};

export const hasToken = () => token !== null;
export const setUnauthorizedHandler = (fn: () => void) => {
  onUnauthorized = fn;
};
export function setToken(t: string | null) {
  token = t;
  if (t) localStorage.setItem("token", t);
  else localStorage.removeItem("token");
}
export const errMsg = (e: unknown) => (e instanceof Error ? e.message : "Что-то пошло не так");

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (typeof init.body === "string") headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch("/api" + path, { ...init, headers });
  } catch {
    throw new ApiError(0, "Нет связи с сервером");
  }
  if (!res.ok) {
    let msg = `Ошибка ${res.status}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") msg = body.detail;
      else if (res.status === 422) msg = "Проверьте введённые данные";
    } catch {
      /* ответ без тела */
    }
    if (res.status === 401 && !path.startsWith("/auth/")) onUnauthorized();
    throw new ApiError(res.status, msg);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

const json = (body: unknown) => ({ body: JSON.stringify(body) });

export type Stats = {
  saved: number; studied: number; due: number;
  stages: Record<"new" | "learning" | "review" | "relearning" | "unknown", number>;
  days: {date: string; added: number; reviews: number; recalled: number}[];
  books: {id: number; title: string; total: number; paragraph: number}[];
};

export const api = {
  bookDifficulty: (id: number, signal: AbortSignal) =>
    request<DifficultyReport>("/difficulty/books/" + id, { signal }),
  recommendations: (lang: Lang, signal: AbortSignal) =>
    request<DifficultyRecommendations>("/difficulty/recommendations?" + new URLSearchParams({ lang }), { signal }),
  statistics: (query: string, signal: AbortSignal) => request<Stats>("/statistics?" + query, { signal }),
  markRead: (book: number, paragraph: number) =>
    request("/statistics/books/" + book, { method: "PUT", ...json({ paragraph }) }),
  login: (email: string, password: string) =>
    request<{ token: string }>("/auth/login", { method: "POST", ...json({ email, password }) }),
  register: (email: string, password: string) =>
    request<{ token: string }>("/auth/register", { method: "POST", ...json({ email, password }) }),
  me: () => request<{ id: number; email: string }>("/auth/me"),

  books: () => request<Book[]>("/books"),
  publicBooks: () => request<Book[]>("/books/public"),
  book: (id: number | string) => request<Book>(`/books/${id}`),
  upload: (file: File, lang: Lang, title: string) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("lang", lang);
    fd.append("title", title);
    return request<Book>("/books", { method: "POST", body: fd });
  },
  patchBook: (id: number, patch: { title?: string; visibility?: Book["visibility"] }) =>
    request<Book>(`/books/${id}`, { method: "PATCH", ...json(patch) }),
  reprocessBook: (id: number) => request<Book>(`/books/${id}/reprocess`, { method: "POST" }),
  deleteBook: (id: number) => request<void>(`/books/${id}`, { method: "DELETE" }),
  paragraphs: (id: number, offset: number, limit: number) =>
    request<Para[]>(`/books/${id}/paragraphs?offset=${offset}&limit=${limit}`),

  grammarCatalog: (lang: Lang, signal?: AbortSignal) =>
    request<GrammarCatalog>("/grammar?" + new URLSearchParams({ lang }), { signal }),
  dictionarySources: () => request<DictionarySource[]>("/dictionary/sources"),
  lookup: (lang: Lang, token: Token, context: string, targetLang: TargetLang = lang === "ru" ? "en" : "ru", signal?: AbortSignal) =>
    request<LookupCard>("/lookup", { method: "POST", ...json({ lang, token, context: Array.from(context).slice(0, 400).join(""), target_lang: targetLang }), signal }),
  translate: (lang: Lang, text: string, explain: boolean, targetLang: TargetLang = lang === "ru" ? "en" : "ru") =>
    request<TranslateOut>("/translate", { method: "POST", ...json({ lang, text, explain, target_lang: targetLang }) }),
  wordMeanings: (body: WordMeaningsIn, signal?: AbortSignal) =>
    request<WordMeaningsOut>("/lookup/meanings", { method: "POST", ...json(body), signal }),
  expressions: (body: ExpressionLookupIn, signal?: AbortSignal) =>
    request<ExpressionLookupOut>("/lookup/expressions", { method: "POST", ...json(body), signal }),
  contextLookup: (body: ContextLookupIn) =>
    request<ContextLookupOut>("/lookup/context", { method: "POST", ...json(body) }),

  adaptivePlan: (lang: Lang, target: TargetLang, goal: number, tz: string, signal?: AbortSignal) =>
    request<AdaptivePlan>("/learning/plan?" + new URLSearchParams({
      lang, target_lang: target, goal: String(goal), tz,
    }), { signal, cache: "no-store" }),
  studyNext: (lang?: Lang, target?: TargetLang, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    if (lang) params.set("lang", lang);
    if (target) params.set("target_lang", target);
    return request<StudyQueue>("/study/next?" + params.toString(), { signal, cache: "no-store" });
  },
  studyReview: (card: StudyCard, rating: StudyRating) =>
    request<{ due_at: string }>("/study/review", { method: "POST", ...json({
      item_id: card.item_id, target_lang: card.target_lang, review_token: card.review_token, rating,
    }) }),

  vocab: (lang?: Lang) => request<VocabItem[]>("/vocab" + (lang ? `?lang=${lang}` : "")),
  vocabKeys: (lang: Lang, signal?: AbortSignal) =>
    request<VocabKey[]>(`/vocab/keys?lang=${lang}`, { signal }),
  addVocab: (item: VocabSave) =>
    request<VocabItem>("/vocab", { method: "POST", ...json(item) }),
  removeVocab: (id: number) => request<void>(`/vocab/${id}`, { method: "DELETE" }),
  removeVocabTranslation: (id: number, target: TargetLang) =>
    request<void>(`/vocab/${id}/translations/${target}`, { method: "DELETE" }),
};

export const LANG_NAME: Record<Lang, string> = { ja: "Японский", ko: "Корейский", en: "Английский", ru: "Русский" };
