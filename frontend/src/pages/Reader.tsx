import { memo, MouseEvent as ReactMouseEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, Book, DictionarySource, errMsg, ExpressionLookupIn, GrammarView, Lang, LookupCard, Para, TargetLang, TARGET_LANGS, TARGET_LANG_NAME, Token, TranslateOut, VocabKey } from "../api";
import "../kb.css";
import {
  ContextCache, canSaveLookup, lookupMatchesLanguage, makeVocabSave, vocabKey, vocabSavedWords, cpLength, cpSlice, displayGloss, expressionInput, makeContextInput, phraseSelection, rangeRequest,
  relativeSelection, responseMatchesInput, reuseTranslation, sentenceAt, sentenceRequest,
  suggestedMatch, tokenRanges, translationMatchesLanguage, wordSelection,
  type ParagraphRange, type SourceSelection, type TextRequest,
} from "../readerContext";
import { ContextMatch, Highlight, type ContextState } from "./ContextMatch";
import WordBreakdown from "./WordBreakdown";
import { ExpressionLookup } from "./ExpressionList";
import { SpeechButton, useSpeechManager } from "../tts/SpeechUi";
import { spokenWord } from "../tts/speech";
import { grammarUrl } from "../grammarReference";

const PAGE = 30;
type Sel = { pi: number; ti: number };
type SelectedText = { text: string; range: ParagraphRange | null };

const Paragraph = memo(function Paragraph(props: {
  p: Para;
  pi: number;
  lang: Lang;
  selTi: number | null;
  saved: Set<string>;
  contextRange: ParagraphRange | null;
  onTranslate: (pi: number) => void;
}) {
  const { p, pi, lang, selTi, saved, contextRange, onTranslate } = props;
  const ranges = contextRange ? tokenRanges(p.tokens) : [];
  function content(t: Token, ti: number) {
    const r = ranges[ti];
    if (!r || !contextRange || contextRange.start >= r.end || contextRange.end <= r.start) return t.s;
    return <Highlight text={t.s} range={{ start: Math.max(0, contextRange.start-r.start),
      end: Math.min(r.end, contextRange.end)-r.start }} className="context-source" />;
  }
  return (
    <div className="para">
      <p lang={lang} data-paragraph={pi}>
        {p.tokens.map((t, ti) =>
          t.t === "w" ? (
            <span
              key={ti}
              data-pi={pi}
              data-ti={ti}
              className={"w" + (selTi === ti ? " on" : "") + (saved.has(t.l || t.s) ? " saved" : "")}
            >
              {content(t, ti)}
            </span>
          ) : (
            contextRange ? <span key={ti}>{content(t, ti)}</span> : t.s
          ),
        )}
      </p>
      <button className="para-btn" onClick={() => onTranslate(pi)}>
        Перевести абзац
      </button>
    </div>
  );
});

const KIND_LABEL: Record<LookupCard["kind"], string> = { word: "Слово", grammar: "Грамматика", name: "Имя / название" };
const TRUST_LABEL: Record<LookupCard["trust"], string> = {
  curated: "Справочник",
  dictionary: "Словарь",
  auto: "Автоматически, возможна неточность",
};

function GrammarLink({ lang, id }: { lang: Lang; id: string }) {
  return <Link className="small grammar-reader-link" to={grammarUrl(lang, id)}
    target="_blank" rel="noopener noreferrer" title="Откроется в новой вкладке">Открыть в справочнике ↗</Link>;
}

function GrammarBlock({ g, lang }: { g: GrammarView; lang: Lang }) {
  return (
    <>
      <p className="explain">{g.explanation}</p>
      {g.reference_id && <GrammarLink lang={lang} id={g.reference_id}/>}
      {g.examples.length > 0 && (
        <ul className="examples">
          {g.examples.map((ex, i) => (
            <li key={i}>
              <div className="src" lang={lang}>{ex.src}</div>
              <div className="muted small">{ex.ru}</div>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function DictionarySources() {
  const [sources, setSources] = useState<DictionarySource[] | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const load = async () => {
    if (loading || sources !== null) return;
    setLoading(true);
    setError("");
    try { setSources(await api.dictionarySources()); }
    catch (e) { setError(errMsg(e)); }
    finally { setLoading(false); }
  };
  const safeLink = (url: string | null) => url && /^https?:\/\//i.test(url) ? url : undefined;
  return <details className="small" onToggle={e => { if (e.currentTarget.open) void load(); }}>
    <summary>Источники словарных данных</summary>
    {loading && <p className="muted">Загрузка…</p>}
    {error && <p className="error">{error} <button className="btn ghost small" onClick={() => void load()}>Повторить</button></p>}
    {sources?.length === 0 && <p className="muted">Дополнительные словарные наборы не подключены.</p>}
    {sources?.map(s => <div key={s.key + ":" + s.version} className="card">
      <b>{s.title} ({s.version})</b>
      <p>{safeLink(s.source_url) && <a href={safeLink(s.source_url)} target="_blank" rel="noreferrer">Исходный словарь</a>}</p>
      <p>{safeLink(s.license_url) ? <a href={safeLink(s.license_url)} target="_blank" rel="noreferrer">{s.license_name}</a> : s.license_name}</p>
      <p className="muted">{s.attribution}</p>
    </div>)}
  </details>;
}

function WordCard(props: {
  tok: Token;
  lang: Lang;
  card: LookupCard | null;
  targetLang: TargetLang;
  lookupErr: string;
  saved: boolean;
  saving: boolean;
  onSave: () => void;
  onSentence: () => void;
  onParagraph: () => void;
  onContext: (() => void) | null;
  contextBusy: boolean;
  expression: ExpressionLookupIn | null;
  speechSentence: string | null;
  speechScope: string;
}) {
  const { tok, lang, card, targetLang, lookupErr, saved, saving, onSave, onSentence, onParagraph, onContext, contextBusy } = props;
  const reading = card?.reading ?? (lang === "ja" ? tok.r : tok.ro);
  const showReading = reading && reading !== tok.s;
  const canSave = canSaveLookup(card, lang, targetLang, tok.s);
  const otherGlosses = [...new Set(card?.entries.map(e => displayGloss(
    (e.glosses?.[targetLang] ?? (targetLang === "en" ? e.en : targetLang === "ru" ? e.ru : [])).join("; "),
    e.excluded_alternatives,
  )).filter(g => g && g !== card.translation) ?? [])];
  const supplementalGlosses = card?.supplemental_glosses?.filter(
    g => g.lang !== targetLang && g.lang !== lang && g.values.length > 0,
  ) ?? [];
  const nameKinds = card?.name?.kinds.filter(k => k.toLowerCase() !== tok.pl?.toLowerCase()) ?? [];
  return (
    <section className="card" aria-live="polite">
      <div className="headword" lang={lang}>
        {showReading ? (
          <ruby>
            {tok.s}
            <rt>{reading}</rt>
          </ruby>
        ) : (
          tok.s
        )}
      </div>
      {lang === "ja" && tok.ro && <div className="muted">{tok.ro}</div>}
      <div className="tts-row">
        <SpeechButton lang={lang} text={spokenWord(lang, tok.s, tok.s, tok.r)}
          label="Озвучить слово" scope={props.speechScope} />
        {props.speechSentence && <SpeechButton lang={lang} text={props.speechSentence}
          label="Озвучить предложение" scope={props.speechScope} />}
      </div>
      <div className="facts">
        {card && <span className="kind-badge">{KIND_LABEL[card.kind]}</span>}
        {card && card.source && <span className={"trust " + card.trust}>{TRUST_LABEL[card.trust]}</span>}
        {tok.l && tok.l !== tok.s && (
          <span>
            Словарная форма: <b lang={lang}>{tok.l}</b>
          </span>
        )}
        {tok.pl && <span>{tok.pl}</span>}
        {card?.level && <span className="badge">{card.level}</span>}
      </div>

      {!card && !lookupErr && <span className="muted">Ищу…</span>}
      {lookupErr && <span className="error small">{lookupErr}</span>}

      {card?.kind === "grammar" && card.grammar && (
        <>
          <b>{card.grammar.title}</b>
          <GrammarBlock g={card.grammar} lang={lang} />
        </>
      )}

      {card?.kind === "name" && card.name && (
        <>
          {nameKinds.length > 0 && <div className="muted small">{nameKinds.join(" / ")}</div>}
          {card.translation && <>
            <div className="muted small">Чтение кириллицей</div>
            <p className="translit" lang="ru">{card.translation}</p>
          </>}
          {card.name.alternatives.length > 0 && (
            <ul className="alt-readings">
              {card.name.alternatives.map((a, i) => (
                <li key={i}>
                  Другое чтение: <span lang={lang}>{a.reading}</span> — {a.translit}
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      {card?.kind === "word" && (
        <div className="meaning">
          {card.translation && <>
            <div className="muted small">{card.source?.startsWith("mt:") ? "Автоперевод" : "Значение"} · {TARGET_LANG_NAME[targetLang]}</div>
            <div className="ru" lang={card.translation_lang ?? targetLang}>{card.translation}</div>
          </>}
          {card.entries.some(e => e.dataset_key?.startsWith("wikdict-") || e.dataset_key === "krdict-ko") && (
            <>
              {card.entries.some(e => e.dataset_key?.startsWith("wikdict-")) && <div className="muted small">WikDict · <a href={"https://" + lang + ".wiktionary.org/wiki/" + encodeURIComponent(card.lemma)} target="_blank" rel="noreferrer">Wiktionary</a></div>}
              {card.entries.some(e => e.dataset_key === "krdict-ko") && <div className="muted small"><a href="https://krdict.korean.go.kr/rus" target="_blank" rel="noreferrer">KRDict · Национальный институт корейского языка</a></div>}
            </>
          )}
          {otherGlosses.length > 0 && <details className="small">
            <summary>Другие словарные значения · {TARGET_LANG_NAME[targetLang]}</summary>
            <ul>{otherGlosses.map(g => <li key={g} lang={targetLang}>{g}</li>)}</ul>
          </details>}
          {supplementalGlosses.length > 0 && (
            <details className="small supplemental-glosses" key={JSON.stringify([lang, targetLang, card.title, card.lemma])}>
              <summary>Значения на других языках</summary>
              {supplementalGlosses.map(g => (
                <div className="muted" key={g.lang}>
                  Другой язык словаря · {TARGET_LANG_NAME[g.lang]}{g.dataset_keys.length ? " (" + g.dataset_keys.join(", ") + ")" : ""}: <span lang={g.lang}>{g.values.join("; ")}</span>
                </div>
              ))}
            </details>
          )}
        </div>
      )}

      {card && card.parts.length > 0 && (
        <ul className="parts">
          {card.parts.map((p, i) => (
            <li key={i}>
              <b lang={lang}>{p.form}</b> — {p.label}
              {p.kb && (
                <details className="part-kb">
                  <summary>{p.kb.title}</summary>
                  <GrammarBlock g={p.kb} lang={lang} />
                </details>
              )}
            </li>
          ))}
        </ul>
      )}

      {card && card.kanji.length > 0 && (
        <div className="kanji-list">
          {card.kanji.map((k) => (
            <div className="kanji-chip" key={k.literal}>
              <span className="lit" lang={lang}>{k.literal}</span>
              {(() => {
                const code = targetLang === "en" ? (k.meanings_en.length ? "en" : "ru") : (k.meanings_ru.length ? "ru" : "en");
                const values = code === "en" ? k.meanings_en : k.meanings_ru;
                return <span lang={code}>{code !== targetLang && values.length > 0 ? code.toUpperCase() + ": " : ""}{values.slice(0, 3).join(", ")}</span>;
              })()}
              <div className="muted">
                {k.on.length > 0 && <span lang="ja">{k.on.slice(0, 2).join("・")} </span>}
                {k.kun.length > 0 && <span lang="ja">{k.kun.slice(0, 2).join("・")}</span>}
              </div>
            </div>
          ))}
        </div>
      )}

      {card?.notice && <p className="notice">{card.notice}</p>}
      {props.expression && <ExpressionLookup key={JSON.stringify(props.expression)} input={props.expression} />}

      <div className="actions">
        {card?.kind !== "grammar" && (
          <button className="btn primary small" onClick={onSave} disabled={saved || saving || !canSave}>
            {saved ? "В словаре" : saving ? "Сохраняю…" : "Сохранить в словарь"}
          </button>
        )}
        <button className="btn ghost small" onClick={onSentence}>Предложение</button>
        <button className="btn ghost small" onClick={onParagraph}>Абзац</button>
        {onContext && <button className="btn ghost small" onClick={onContext} disabled={contextBusy}>
          {contextBusy ? "Сопоставляю…" : "Сопоставить"}
        </button>}
      </div>
    </section>
  );
}

function TranslationCard(props: {
  req: TextRequest;
  showGrammar: boolean;
  lang: Lang;
  tr: TranslateOut | null;
  err: string;
  loading: boolean;
  context: ContextState | null;
  contextBusy: boolean;
  onRetry: () => void;
  onClear: () => void;
  onClose: () => void;
}) {
  const { req, showGrammar, lang, tr, err, loading, context, contextBusy, onRetry, onClear, onClose } = props;
  const match = context?.input && context.result && context.input.target_lang === req.targetLang &&
    context.input.text === req.text &&
    context.input.translation === tr?.translation ? suggestedMatch(context.input, context.result) : null;
  const sourceRange = context && req.origin && context.selection.pi === req.origin.pi &&
    req.origin.start <= context.selection.start && context.selection.end <= req.origin.end
    ? { start: context.selection.start-req.origin.start, end: context.selection.end-req.origin.start } : null;
  return (
    <section className="card" aria-live="polite">
      <div className="card-head">
        <b>{req.label}</b>
        <button className="linklike" onClick={onClose} aria-label="Закрыть перевод">Закрыть</button>
      </div>
      <p className="orig" lang={lang}><Highlight text={req.text} range={sourceRange} className="context-source" /></p>
      <SpeechButton lang={lang} text={req.text} label="Озвучить оригинал"
        scope={JSON.stringify([req.origin, req.targetLang, req.label])} />
      {loading && <p className="muted">Перевожу…</p>}
      {err && <p className="error">{err}</p>}
      {!tr && context && <ContextMatch state={context} busy={contextBusy} onRetry={onRetry} onClear={onClear} />}
      {tr && (
        <>
          <p className="ru" lang={req.targetLang}><Highlight text={tr.translation} range={match?.span ?? null} className="context-target" /></p>
          {context && <ContextMatch state={context} busy={contextBusy} onRetry={onRetry} onClear={onClear} />}
          <div className="facts">
            <span className="badge">{tr.source === "claude" ? "Claude" : "Локальный перевод"}</span>
            <span className="badge">{req.targetLang.toUpperCase()}</span>
            {tr.level && <span className="badge">{tr.level}</span>}
          </div>
          {showGrammar && (
            <>
              {tr.tip && <p>{tr.tip}</p>}
              {tr.notes.length > 0 && (
                <>
                  <h3>Грамматика</h3>
                  <ul className="notes">
                    {tr.notes.map((n, i) => (
                      <li key={i}>
                        <b lang={lang}>{n.pattern}</b>
                        <div>{n.explanation}</div>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {!!tr.grammar_patterns?.length && (
                <>
                  <h3>Распознанные конструкции</h3>
                  <p className="muted small">{lang === "ru" ? "Предположительный разбор по словарным формам. Связи между словами могут быть неоднозначны." : "Предположительный разбор по правилам."}</p>
                  <ul className="notes">
                    {tr.grammar_patterns.map((g, i) => (
                      <li key={i}>
                        <b lang={lang}>{g.surface}</b>
                        {(lang === "en" || lang === "ru") && <div lang={lang} className="small">{g.pattern}</div>}
                        <div>{g.meaning}</div>
                        <GrammarLink lang={lang} id={"pattern:" + g.id}/>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              <WordBreakdown key={JSON.stringify([lang, req.targetLang, req.text, tr.translation])}
                req={req} lang={lang} tr={tr} />
            </>
          )}
        </>
      )}
    </section>
  );
}

export default function Reader() {
  const { id } = useParams();
  return <ReaderBook key={id} id={id!} />;
}

function ReaderBook({ id }: { id: string }) {
  const speech = useSpeechManager();
  const [book, setBook] = useState<Book | null>(null);
  const [paras, setParas] = useState<Para[]>([]);
  const [done, setDone] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [vocabKeys, setVocabKeys] = useState<VocabKey[]>([]);
  const pendingSaves = useRef(new Set<string>());
  const [savingKeys, setSavingKeys] = useState<Set<string>>(new Set());
  const [saveError, setSaveError] = useState<{key: string; message: string} | null>(null);

  const [mark, setMark] = useState<{book: number; idx: number; message: string; busy: boolean}>();
  async function markRead(bookId: number, idx: number) {
    setMark({book: bookId, idx, message: "Сохраняю…", busy: true});
    try {
      await api.markRead(bookId, idx + 1);
      setMark({book: bookId, idx, message: "Прочитано по абзац " + (idx + 1), busy: false});
    } catch (e) {
      setMark({book: bookId, idx, message: errMsg(e), busy: false});
    }
  }

  const [sel, setSel] = useState<Sel | null>(null);
  const [card, setCard] = useState<LookupCard | null>(null);
  const navigate = useNavigate();
  const [lookupErr, setLookupErr] = useState("");

  const [showGrammar, setShowGrammar] = useState(true);
  const [targetLang, setTargetLang] = useState<TargetLang>("ru");
  const [req, setReq] = useState<TextRequest | null>(null);
  const [tr, setTr] = useState<TranslateOut | null>(null);
  const [trErr, setTrErr] = useState("");
  const [trLoading, setTrLoading] = useState(false);
  const [selectedText, setSelectedText] = useState<SelectedText | null>(null);
  const [context, setContext] = useState<ContextState | null>(null);
  const [contextBusy, setContextBusy] = useState(false);
  const contextRunning = useRef(false);
  const contextSeq = useRef(0);
  const contextCache = useRef(new ContextCache());
  const reqSeq = useRef(0);
  const articleRef = useRef<HTMLElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  const sentinel = useRef<HTMLDivElement>(null);

  useEffect(() => () => {
    // On leaving a book, ignore late responses and do not start a second
    // stage of a contextual request whose translation is still in flight.
    reqSeq.current++;
    contextSeq.current++;
  }, []);

  useEffect(() => {
    if (context?.phase !== "done" && context?.phase !== "error") return;
    const panel = panelRef.current;
    const block = panel?.querySelector(".context-match");
    if (!panel || !block) return;
    // Reveal the result inside the independently scrolling panel, particularly
    // on mobile. Do not scroll the book itself.
    const viewport = panel.getBoundingClientRect();
    const rect = block.getBoundingClientRect();
    if (rect.height > viewport.height || rect.top < viewport.top) {
      panel.scrollTop += rect.top - viewport.top - 8;
    } else if (rect.bottom > viewport.bottom) {
      panel.scrollTop += rect.bottom - viewport.bottom + 8;
    }
  }, [context]);

  useEffect(() => {
    api.book(id!).then(b => { setTargetLang(TARGET_LANGS[b.lang][0]); setBook(b); }).catch((e) => setError(errMsg(e)));
  }, [id]);

  useEffect(() => {
    if (!book) return;
    const controller = new AbortController();
    api.vocabKeys(book.lang, controller.signal).then(keys => {
      if (!controller.signal.aborted) {
        // Merge a save completed while the initial key request was pending.
        setVocabKeys(current => [...new Map([...keys, ...current].map(k => [vocabKey(k.word, k.target_lang), k])).values()]);
      }
    }).catch(() => {});
    return () => controller.abort();
  }, [book]);

  const loadMore = useCallback(async () => {
    if (!book || loading || done) return;
    setLoading(true);
    try {
      const rows = await api.paragraphs(book.id, paras.length, PAGE);
      setParas((p) => [...p, ...rows]);
      if (rows.length < PAGE) setDone(true);
    } catch (e) {
      setError(errMsg(e));
      setDone(true);
    } finally {
      setLoading(false);
    }
  }, [book, loading, done, paras.length]);

  useEffect(() => {
    const el = sentinel.current;
    if (!el) return;
    const io = new IntersectionObserver((entries) => {
      if (entries[0].isIntersecting) loadMore();
    }, { rootMargin: "600px" });
    io.observe(el);
    return () => io.disconnect();
  }, [loadMore]);

  // перевод слова при выборе
  useEffect(() => {
    if (!sel || !book) return;
    const p = paras[sel.pi];
    const t = p?.tokens[sel.ti];
    if (!t) return;
    const controller = new AbortController();
    setCard(null);
    setLookupErr("");
    api
      .lookup(book.lang, t, sentenceAt(p, sel.ti, book.lang), targetLang, controller.signal)
      .then((r) => {
        if (controller.signal.aborted) return;
        if (!lookupMatchesLanguage(r, book.lang, targetLang, t.s)) {
          setLookupErr("Сервер вернул карточку без нужной языковой пары.");
          return;
        }
        setCard(r);
      })
      .catch((e) => !controller.signal.aborted && setLookupErr(errMsg(e)));
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sel, book, targetLang]);

  const clearContext = useCallback(() => {
    contextSeq.current++;
    setContext(null);
  }, []);

  const loadTranslation = useCallback(async (next: TextRequest): Promise<TranslateOut | null> => {
    if (!book) return null;
    const seq = ++reqSeq.current;
    setReq(next);
    setTr(null);
    setTrErr("");
    setTrLoading(true);
    try {
      const out = await api.translate(book.lang, next.text, false, next.targetLang);
      if (seq !== reqSeq.current) return null;
      if (!translationMatchesLanguage(out, book.lang, next.targetLang)) {
        throw new Error("Сервер вернул перевод без нужной языковой пары. Обновите API и повторите.");
      }
      setTr(out);
      return out;
    } catch (e) {
      if (seq === reqSeq.current) setTrErr(errMsg(e));
      return null;
    } finally {
      if (seq === reqSeq.current) setTrLoading(false);
    }
  }, [book]);

  const runTranslate = useCallback((next: TextRequest) => {
    clearContext();
    void loadTranslation(next);
  }, [clearContext, loadTranslation]);

  const translateParagraph = useCallback((pi: number) => {
    const p = paras[pi];
    if (!p) return;
    const next = rangeRequest(p, { pi, start: 0, end: cpLength(p.text) }, "Абзац", targetLang);
    if (next) runTranslate(next);
  }, [paras, runTranslate, targetLang]);

  function translateSentence() {
    if (!sel || !book) return;
    const p = paras[sel.pi];
    const word = wordSelection(p, sel.pi, sel.ti);
    const next = word && sentenceRequest(p, word, book.lang, targetLang);
    if (!next && (book.lang === "en" || book.lang === "ru")) {
      setLookupErr("Не удалось определить границы предложения.");
      return;
    }
    runTranslate(next || { text: sentenceAt(p, sel.ti, book.lang), label: "Предложение", targetLang, origin: null });
  }

  function translateSelected() {
    if (!selectedText) return;
    const r = selectedText.range;
    const next = r && paras[r.pi] && rangeRequest(paras[r.pi], r, "Выделенное", targetLang);
    runTranslate(next && next.text === selectedText.text
      ? next : { text: selectedText.text, label: "Выделенное", targetLang, origin: null });
  }

  async function runContext(selection: SourceSelection) {
    if (!book || (targetLang === "ja" || targetLang === "ko") || contextRunning.current) return;
    const p = paras[selection.pi];
    if (!p) return;
    const sentence = sentenceRequest(p, selection, book.lang, targetLang);
    const seq = ++contextSeq.current;
    // Keep the ordinary word card for a word; a phrase is not a dictionary lemma.
    if (selection.kind === "phrase") {
      setSel(null);
      setCard(null);
      window.getSelection()?.removeAllRanges();
    }
    contextRunning.current = true;
    setContextBusy(true);
    const current = () => seq === contextSeq.current;
    try {
      if (!sentence || cpLength(sentence.text) > 1000) {
        setContext({ selection, targetLang, phase: "error", error: "Не удалось выделить одно допустимое предложение (до 1000 символов)." });
        return;
      }
      let next = sentence;
      let out: TranslateOut | null = null;
      // Use the already displayed, position-identified translation when safe.
      // Otherwise translate exactly one sentence, with local-only explanation mode.
      if (reuseTranslation(req, tr, sentence, p, selection, book.lang)) {
        next = req!;
        out = tr!;
      } else {
        setContext({ selection, targetLang, phase: "translation" });
        out = await loadTranslation(next);
      }
      if (!current()) return;
      if (!out) {
        setContext({ selection, targetLang, phase: "error", error: "Не удалось получить перевод предложения." });
        return;
      }
      const input = makeContextInput(next, p, selection, book.lang, out);
      if (!input) {
        setContext({ selection, targetLang, phase: "error", error: "Перевод или исходные границы не подходят для сопоставления." });
        return;
      }
      setContext({ selection, targetLang, phase: "analysis", input });
      const result = contextCache.current.get(input) ?? await api.contextLookup(input);
      if (!current()) return;
      if (!responseMatchesInput(input, result) ||
          (result.status === "suggested" && !suggestedMatch(input, result))) {
        setContext({ selection, targetLang, phase: "error", error: "Ответ не соответствует выделению. Подсветка отключена." });
        return;
      }
      contextCache.current.put(input, result);
      setContext({ selection, targetLang, phase: "done", input, result });
    } catch (e) {
      if (current()) setContext({ selection, targetLang, phase: "error", error: errMsg(e) });
    } finally {
      contextRunning.current = false;
      setContextBusy(false);
    }
  }

  function closeTranslation() {
    reqSeq.current++;
    clearContext();
    setReq(null);
    setTr(null);
    setTrLoading(false);
    setTrErr("");
  }

  function changeTargetLanguage(next: TargetLang) {
    if (!book || next === targetLang || !TARGET_LANGS[book.lang].includes(next)) return;
    speech.stop();
    setCard(null);
    setLookupErr("");
    setTargetLang(next);
    // Keep the exact open text, label and origin. A new translation replaces
    // the old one in the same card; changing language with no card is idle.
    // runTranslate invalidates both request sequences via clearContext and
    // loadTranslation. A pending contextual inference keeps its busy slot,
    // but neither its old highlight nor its result may update this card.
    if (req) {
      runTranslate({ ...req, targetLang: next });
    } else {
      closeTranslation();
    }
  }

  useEffect(() => {
    const onChange = () => {
      const s = window.getSelection();
      if (!s || s.isCollapsed || !s.rangeCount || !articleRef.current?.contains(s.anchorNode) ||
          !articleRef.current.contains(s.focusNode)) {
        setSelectedText(null);
        return;
      }
      const text = s.toString().trim().slice(0, 3000);
      if (text.length <= 1) {
        setSelectedText(null);
        return;
      }
      const r = s.getRangeAt(0);
      const paraOf = (n: Node) => (n instanceof Element ? n : n.parentElement)?.closest<HTMLElement>("p[data-paragraph]");
      const el = paraOf(r.startContainer);
      let range: ParagraphRange | null = null;
      if (el && el === paraOf(r.endContainer)) {
        const pi = Number(el.dataset.paragraph);
        const p = paras[pi];
        if (p && el.textContent === p.text) {
          const prefix = document.createRange();
          prefix.selectNodeContents(el);
          prefix.setEnd(r.startContainer, r.startOffset);
          const raw = r.toString(), start = cpLength(prefix.toString()), end = start + cpLength(raw);
          if (cpSlice(p.text, start, end) === raw) {
            const next = rangeRequest(p, { pi, start, end }, "Выделенное", targetLang);
            if (next?.text === text) range = next.origin;
          }
        }
      }
      if (context && (range?.pi !== context.selection.pi ||
          range.start !== context.selection.start || range.end !== context.selection.end)) {
        clearContext();
      }
      setSelectedText({ text, range });
    };
    document.addEventListener("selectionchange", onChange);
    return () => document.removeEventListener("selectionchange", onChange);
  }, [paras, context, clearContext, targetLang]);

  function onTextClick(e: ReactMouseEvent) {
    if (window.getSelection()?.toString().trim()) return;
    const el = (e.target as HTMLElement).closest<HTMLElement>("[data-ti]");
    if (el) {
      const next = { pi: Number(el.dataset.pi), ti: Number(el.dataset.ti) };
      if (sel?.pi !== next.pi || sel.ti !== next.ti) {
        speech.stop();
        clearContext();
        setCard(null);
        setLookupErr("");
        setSel(next);
      }
    }
  }

  async function saveWord() {
    if (!sel || !book) return;
    const p = paras[sel.pi];
    const t = p.tokens[sel.ti];
    const input = makeVocabSave(card, book.lang, targetLang, t, sentenceAt(p, sel.ti, book.lang), book.id);
    if (!input) return;
    const key = vocabKey(input.word, input.target_lang);
    if (pendingSaves.current.has(key) || vocabKeys.some(k => vocabKey(k.word, k.target_lang) === key)) return;
    pendingSaves.current.add(key);
    setSavingKeys(new Set(pendingSaves.current));
    setSaveError(null);
    try {
      const result = await api.addVocab(input);
      if (result.lang !== input.lang || result.word !== input.word ||
          !result.translations?.some(v => v.target_lang === input.target_lang)) {
        throw new Error("Сервер не подтвердил сохранение выбранного языка.");
      }
      setVocabKeys(current => [...new Map([...current, {word: input.word, target_lang: input.target_lang}]
        .map(k => [vocabKey(k.word, k.target_lang), k])).values()]);
    } catch (e) {
      // A late save error must not appear on another word or target.
      setSaveError({key, message: errMsg(e)});
    } finally {
      pendingSaves.current.delete(key);
      setSavingKeys(new Set(pendingSaves.current));
    }
  }

  const saved = useMemo(() => vocabSavedWords(vocabKeys, targetLang), [vocabKeys, targetLang]);
  if (error && !book) return <main className="page"><p className="error">{error}</p><Link to="/">К библиотеке</Link></main>;
  if (!book) return <p className="center-note">Загрузка…</p>;

  const tok = sel ? paras[sel.pi]?.tokens[sel.ti] : null;
  const activeCard = tok && card && lookupMatchesLanguage(card, book.lang, targetLang, tok.s) ? card : null;
  const selectedLemma = activeCard?.lemma || tok?.l || tok?.s || "";
  const selectionKey = vocabKey(selectedLemma, targetLang);
  const word = sel && paras[sel.pi] ? wordSelection(paras[sel.pi], sel.pi, sel.ti) : null;
  const phrase = selectedText?.range && paras[selectedText.range.pi]
    ? phraseSelection(paras[selectedText.range.pi], selectedText.range) : null;
  const hasPanel = Boolean(tok || req || context);
  // A context result is rendered only alongside the translation request it belongs to.
  const contextForTranslation = context && req?.origin && context.targetLang === req.targetLang &&
    context.selection.pi === req.origin.pi &&
    relativeSelection(req, paras[context.selection.pi], context.selection) ? context : null;

  return (
    <div className={"reader" + (hasPanel ? " has-panel" : "")}>
      <article ref={articleRef} className="text" onClick={onTextClick}>
        <header className="book-head">
          <Link to="/" className="linklike">← Библиотека</Link>
          <h1>{book.title}</h1>
          {book.is_owner && (
            <div className="owner-tools small muted">
              Разбор слов, имён и форм улучшился?{" "}
              <button
                className="linklike"
                onClick={async () => {
                  if (!confirm("Заново разобрать текст книги? Это займёт некоторое время.")) return;
                  try {
                    await api.reprocessBook(book.id);
                    navigate("/");
                  } catch (e) {
                    setError(errMsg(e));
                  }
                }}
              >
                Переобработать книгу
              </button>
            </div>
          )}
        </header>
        {paras.map((p, pi) => (
          <Paragraph
            key={p.idx}
            p={p}
            pi={pi}
            lang={book.lang}
            selTi={sel?.pi === pi ? sel.ti : null}
            saved={saved}
            contextRange={context?.selection.pi === pi ? context.selection : null}
            onTranslate={translateParagraph}
          />
        ))}
        <div ref={sentinel} />
        {loading && <p className="muted">Загружаю текст…</p>}
        {error && <p className="error">{error}</p>}
        {done && !error && paras.length > 0 && <p className="muted end">Конец книги</p>}
      </article>

      <aside ref={panelRef} className="panel" aria-label="Перевод и пояснения">
        <div className="reader-settings">
          <label className="inline small">
            Язык перевода
            <select value={targetLang} onChange={(e) => changeTargetLanguage(e.target.value as TargetLang)}>
              {TARGET_LANGS[book.lang].map(lang => <option key={lang} value={lang}>{TARGET_LANG_NAME[lang]}</option>)}
            </select>
          </label>
          <label className="inline small explain-toggle">
            <input type="checkbox" checked={showGrammar} onChange={(e) => setShowGrammar(e.target.checked)} />
            Грамматический разбор
          </label>
        </div>
        {sel && tok && <div className="small">
          <button className="linklike" disabled={mark?.busy}
            onClick={() => markRead(book.id, paras[sel.pi].idx)}>Прочитано до этого абзаца</button>
          {mark?.book === book.id && mark.idx === paras[sel.pi].idx && <div role="status">{mark.message}</div>}
        </div>}
        <DictionarySources />
        {(targetLang === "ja" || targetLang === "ko") && hasPanel && <p className="muted small">Сопоставление слов и фраз с {targetLang === "ja" ? "японским" : "корейским"} переводом пока недоступно.</p>}
        {!hasPanel && <p className="muted hint">Нажмите на слово, чтобы увидеть чтение и перевод. Выделите фразу, чтобы перевести её целиком.</p>}
        {tok && sel && (
          <WordCard
            tok={tok}
            lang={book.lang}
            card={activeCard}
            targetLang={targetLang}
            lookupErr={lookupErr || (saveError?.key === selectionKey ? saveError.message : "")}
            saved={saved.has(selectedLemma)}
            saving={savingKeys.has(selectionKey)}
            onSave={saveWord}
            onSentence={translateSentence}
            onParagraph={() => translateParagraph(sel.pi)}
            onContext={word && targetLang !== "ja" && targetLang !== "ko" ? () => void runContext(word) : null}
            contextBusy={contextBusy}
            expression={word ? expressionInput(paras[sel.pi], word, book.lang, targetLang) : null}
            speechSentence={word ? sentenceRequest(paras[sel.pi], word, book.lang, targetLang)?.text ?? null : null}
            speechScope={JSON.stringify([sel.pi, sel.ti, targetLang])}
          />
        )}
        {context && !contextForTranslation && (
          <section className="card">
            <ContextMatch state={context} busy={contextBusy}
              onRetry={() => void runContext(context.selection)} onClear={clearContext} />
          </section>
        )}
        {req && (
          <TranslationCard
            req={req}
            showGrammar={showGrammar}
            lang={book.lang}
            tr={tr}
            err={trErr}
            loading={trLoading}
            context={contextForTranslation}
            contextBusy={contextBusy}
            onRetry={() => context && void runContext(context.selection)}
            onClear={clearContext}
            onClose={closeTranslation}
          />
        )}
      </aside>

      {selectedText && (
        <div className="selbar" role="region" aria-label="Выделенный текст">
          <span className="selbar-text" lang={book.lang}>{selectedText.text}</span>
          <button className="btn primary small" onMouseDown={(e) => e.preventDefault()} onClick={translateSelected}>
            Перевести
          </button>
          {phrase && targetLang !== "ja" && targetLang !== "ko" && <button className="btn ghost small" disabled={contextBusy} onMouseDown={(e) => e.preventDefault()}
            onClick={() => void runContext(phrase)}>Сопоставить</button>}
        </div>
      )}
    </div>
  );
}
