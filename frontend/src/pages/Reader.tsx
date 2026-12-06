import { memo, MouseEvent as ReactMouseEvent, useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, Book, errMsg, GrammarView, Lang, LookupCard, Para, Token, TranslateOut } from "../api";
import "../kb.css";

const PAGE = 30;
const CLOSERS = /^[」』）)”"’]+$/;

function endsSentence(t: Token, lang: Lang) {
  return t.t === "x" && (lang === "ja" ? /[。！？!?]/ : /[.!?。]/).test(t.s);
}

function sentenceAt(tokens: Token[], ti: number, lang: Lang): string {
  let a = ti;
  while (a > 0 && !endsSentence(tokens[a - 1], lang)) a--;
  while (a < ti && tokens[a].t === "x" && CLOSERS.test(tokens[a].s.trim())) a++;
  let b = ti;
  while (b < tokens.length - 1 && !endsSentence(tokens[b], lang)) b++;
  while (b < tokens.length - 1 && tokens[b + 1].t === "x" && CLOSERS.test(tokens[b + 1].s.trim())) b++;
  return tokens.slice(a, b + 1).map((t) => t.s).join("").trim();
}

type Sel = { pi: number; ti: number };
type TextReq = { text: string; label: string };

const Paragraph = memo(function Paragraph(props: {
  p: Para;
  pi: number;
  lang: Lang;
  selTi: number | null;
  saved: Set<string>;
  onTranslate: (text: string, label: string) => void;
}) {
  const { p, pi, lang, selTi, saved, onTranslate } = props;
  return (
    <div className="para">
      <p lang={lang}>
        {p.tokens.map((t, ti) =>
          t.t === "w" ? (
            <span
              key={ti}
              data-pi={pi}
              data-ti={ti}
              className={"w" + (selTi === ti ? " on" : "") + (saved.has(t.l ?? "") ? " saved" : "")}
            >
              {t.s}
            </span>
          ) : (
            t.s
          ),
        )}
      </p>
      <button className="para-btn" onClick={() => onTranslate(p.text, "Абзац")}>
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

function GrammarBlock({ g, lang }: { g: GrammarView; lang: Lang }) {
  return (
    <>
      <p className="explain">{g.explanation}</p>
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

function WordCard(props: {
  tok: Token;
  lang: Lang;
  card: LookupCard | null;
  lookupErr: string;
  saved: boolean;
  onSave: () => void;
  onSentence: () => void;
  onParagraph: () => void;
}) {
  const { tok, lang, card, lookupErr, saved, onSave, onSentence, onParagraph } = props;
  const reading = card?.reading ?? (lang === "ja" ? tok.r : tok.ro);
  const showReading = reading && reading !== tok.s;
  const canSave = card !== null && card.kind !== "grammar";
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
          <div className="muted small">{card.name.kinds.join(" / ")}</div>
          {card.translation && <p className="translit">{card.translation}</p>}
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
          {card.translation && <div className="ru">{card.translation}</div>}
          {card.entries.some((e) => e.en.length > 0) && (
            <div className="muted small">
              {card.entries.flatMap((e) => e.en).slice(0, 4).join("; ")}
            </div>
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
              {(k.meanings_ru.length ? k.meanings_ru : k.meanings_en).slice(0, 3).join(", ")}
              <div className="muted">
                {k.on.length > 0 && <span lang="ja">{k.on.slice(0, 2).join("・")} </span>}
                {k.kun.length > 0 && <span lang="ja">{k.kun.slice(0, 2).join("・")}</span>}
              </div>
            </div>
          ))}
        </div>
      )}

      {card?.notice && <p className="notice">{card.notice}</p>}

      <div className="actions">
        {card?.kind !== "grammar" && (
          <button className="btn primary small" onClick={onSave} disabled={saved || !canSave}>
            {saved ? "В словаре" : "Сохранить в словарь"}
          </button>
        )}
        <button className="btn ghost small" onClick={onSentence}>Предложение</button>
        <button className="btn ghost small" onClick={onParagraph}>Абзац</button>
      </div>
    </section>
  );
}

function TranslationCard(props: {
  req: TextReq;
  lang: Lang;
  tr: TranslateOut | null;
  err: string;
  loading: boolean;
  wantExplain: boolean;
  onClose: () => void;
}) {
  const { req, lang, tr, err, loading, wantExplain, onClose } = props;
  return (
    <section className="card" aria-live="polite">
      <div className="card-head">
        <b>{req.label}</b>
        <button className="linklike" onClick={onClose} aria-label="Закрыть перевод">Закрыть</button>
      </div>
      <p className="orig" lang={lang}>{req.text}</p>
      {loading && <p className="muted">Перевожу…</p>}
      {err && <p className="error">{err}</p>}
      {tr && (
        <>
          <p className="ru">{tr.translation}</p>
          <div className="facts">
            <span className="badge">{tr.source === "claude" ? "Claude" : "Локальный перевод"}</span>
            {tr.level && <span className="badge">{tr.level}</span>}
          </div>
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
          {wantExplain && !tr.explained && (
            <p className="muted small">
              Подробные пояснения появятся после подключения Claude: укажите ANTHROPIC_API_KEY в файле .env. Ниже разбор по правилам.
            </p>
          )}
          <details open>
            <summary>Разбор по словам</summary>
            <ul className="words">
              {tr.words.map((w, i) => (
                <li key={i}>
                  <div>
                    <b lang={lang}>{w.surface}</b>
                    {(w.reading || w.romanization) && (
                      <span className="muted"> · {lang === "ja" ? w.reading : w.romanization}</span>
                    )}
                    {w.level && <span className="badge">{w.level}</span>}
                  </div>
                  <div className="muted small">{w.pos}{w.lemma !== w.surface && <> · от <span lang={lang}>{w.lemma}</span></>}</div>
                  {w.parts.length > 1 && (
                    <ul className="parts">
                      {w.parts.map((p, j) => (
                        <li key={j}><b lang={lang}>{p.form}</b> — {p.label}</li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          </details>
        </>
      )}
    </section>
  );
}

export default function Reader() {
  const { id } = useParams();
  const [book, setBook] = useState<Book | null>(null);
  const [paras, setParas] = useState<Para[]>([]);
  const [done, setDone] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState<Set<string>>(new Set());

  const [sel, setSel] = useState<Sel | null>(null);
  const [card, setCard] = useState<LookupCard | null>(null);
  const navigate = useNavigate();
  const [lookupErr, setLookupErr] = useState("");

  const [explain, setExplain] = useState(true);
  const [req, setReq] = useState<TextReq | null>(null);
  const [tr, setTr] = useState<TranslateOut | null>(null);
  const [trErr, setTrErr] = useState("");
  const [trLoading, setTrLoading] = useState(false);
  const [selText, setSelText] = useState("");
  const reqSeq = useRef(0);
  const articleRef = useRef<HTMLElement>(null);
  const sentinel = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.book(id!).then(setBook).catch((e) => setError(errMsg(e)));
  }, [id]);

  useEffect(() => {
    if (book) api.vocabLemmas(book.lang).then((l) => setSaved(new Set(l))).catch(() => {});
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
    let cancelled = false;
    setCard(null);
    setLookupErr("");
    api
      .lookup(book.lang, t, sentenceAt(p.tokens, sel.ti, book.lang))
      .then((r) => !cancelled && setCard(r))
      .catch((e) => !cancelled && setLookupErr(errMsg(e)));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sel, book]);

  const runTranslate = useCallback(
    async (text: string, label: string) => {
      if (!book) return;
      const seq = ++reqSeq.current;
      setReq({ text, label });
      setTr(null);
      setTrErr("");
      setTrLoading(true);
      try {
        const out = await api.translate(book.lang, text, explain);
        if (seq === reqSeq.current) setTr(out);
      } catch (e) {
        if (seq === reqSeq.current) setTrErr(errMsg(e));
      } finally {
        if (seq === reqSeq.current) setTrLoading(false);
      }
    },
    [book, explain],
  );

  useEffect(() => {
    const onChange = () => {
      const s = window.getSelection();
      const text = s && !s.isCollapsed && articleRef.current?.contains(s.anchorNode) ? s.toString().trim() : "";
      setSelText(text.length > 1 ? text.slice(0, 3000) : "");
    };
    document.addEventListener("selectionchange", onChange);
    return () => document.removeEventListener("selectionchange", onChange);
  }, []);

  function onTextClick(e: ReactMouseEvent) {
    if (window.getSelection()?.toString().trim()) return;
    const el = (e.target as HTMLElement).closest<HTMLElement>("[data-ti]");
    if (el) setSel({ pi: Number(el.dataset.pi), ti: Number(el.dataset.ti) });
  }

  async function saveWord() {
    if (!sel || !book) return;
    const p = paras[sel.pi];
    const t = p.tokens[sel.ti];
    const lemma = t.l ?? t.s;
    const first = card?.translation ?? card?.entries[0]?.en[0] ?? null;
    try {
      await api.addVocab({
        lang: book.lang,
        word: lemma,
        surface: t.s,
        reading: (card?.reading ?? (book.lang === "ja" ? t.r : t.ro)) || null,
        translation: first,
        context: sentenceAt(p.tokens, sel.ti, book.lang),
        book_id: book.id,
      });
      setSaved((s) => new Set(s).add(lemma));
    } catch (e) {
      setLookupErr(errMsg(e));
    }
  }

  if (error && !book) return <main className="page"><p className="error">{error}</p><Link to="/">К библиотеке</Link></main>;
  if (!book) return <p className="center-note">Загрузка…</p>;

  const tok = sel ? paras[sel.pi]?.tokens[sel.ti] : null;
  const hasPanel = Boolean(tok || req);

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
            onTranslate={runTranslate}
          />
        ))}
        <div ref={sentinel} />
        {loading && <p className="muted">Загружаю текст…</p>}
        {error && <p className="error">{error}</p>}
        {done && !error && paras.length > 0 && <p className="muted end">Конец книги</p>}
      </article>

      <aside className="panel" aria-label="Перевод и пояснения">
        <label className="inline small explain-toggle">
          <input type="checkbox" checked={explain} onChange={(e) => setExplain(e.target.checked)} />
          Подробные пояснения
        </label>
        {!hasPanel && <p className="muted hint">Нажмите на слово, чтобы увидеть чтение и перевод. Выделите фразу, чтобы перевести её целиком.</p>}
        {tok && sel && (
          <WordCard
            tok={tok}
            lang={book.lang}
            card={card}
            lookupErr={lookupErr}
            saved={saved.has(tok.l ?? "")}
            onSave={saveWord}
            onSentence={() => runTranslate(sentenceAt(paras[sel.pi].tokens, sel.ti, book.lang), "Предложение")}
            onParagraph={() => runTranslate(paras[sel.pi].text, "Абзац")}
          />
        )}
        {req && (
          <TranslationCard
            req={req}
            lang={book.lang}
            tr={tr}
            err={trErr}
            loading={trLoading}
            wantExplain={explain}
            onClose={() => setReq(null)}
          />
        )}
      </aside>

      {selText && (
        <div className="selbar" role="region" aria-label="Выделенный текст">
          <span className="selbar-text" lang={book.lang}>{selText}</span>
          <button className="btn primary small" onMouseDown={(e) => e.preventDefault()} onClick={() => runTranslate(selText, "Выделенное")}>
            Перевести
          </button>
        </div>
      )}
    </div>
  );
}
