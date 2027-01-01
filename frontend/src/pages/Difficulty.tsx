import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, DifficultyRecommendations, DifficultyReport, errMsg, Lang, LANG_NAME } from "../api";

const SCALE: Record<Lang, string> = { ja: "JLPT", ko: "TOPIK", en: "CEFR", ru: "Без шкалы уровней" };
const percent = (n: number, total: number) => total ? (100 * n / total).toFixed(1) + "%" : "—";

function Assessment({ data: d, compact = false }: { data: DifficultyReport; compact?: boolean }) {
  return <section className="card">
    <h3>{d.title}</h3>
    <p className="muted small">{LANG_NAME[d.lang]} · Проанализировано {d.sampled_paragraphs} из {d.total_paragraphs} абзацев
      {d.sampled_paragraphs !== d.requested_paragraphs && ` · Пропущено в выборке: ${d.requested_paragraphs - d.sampled_paragraphs}`}</p>
    {!d.content_tokens ? <p>Недостаточно данных лексического анализа. Проверьте, что книга обработана.</p> : <>
      <div className="stats-grid">
        <div><strong>{d.content_tokens}</strong>Значимых слов (вхождений)</div>
        <div><strong>{d.unique_lemmas}</strong>Разных лемм</div>
        <div><strong>{d.mean_sentence_words ?? "—"}</strong>Слов в предложении, в среднем</div>
      </div>
      <h4>Лексическая оценка · {SCALE[d.lang]}</h4>
      {d.lexical_estimate ? <p>Ориентир: <strong>{d.lexical_estimate}</strong> — не менее 80% размеченных вхождений имеют этот или более простой уровень.</p>
        : <p className="muted">{d.lang === "ru" ? "Для русского нет подключённой уровневой шкалы." : "Недостаточно слов с уровнем для оценки."}</p>}
      {d.lang !== "ru" && <>
        <p className="small">Уровень найден для {d.levelled_tokens} из {d.content_tokens} вхождений ({percent(d.levelled_tokens,d.content_tokens)}).</p>
        {!compact && <>
          {Object.entries(d.level_counts).map(([level, n]) => <div key={level} className="stats-stage">
            {level}<progress aria-label={level} value={n} max={d.content_tokens}/>{n}
          </div>)}
          <div className="stats-stage">Без уровня<progress aria-label="Без уровня" value={d.unlevelled_tokens} max={d.content_tokens}/>{d.unlevelled_tokens}</div>
        </>}
      </>}
      <h4>Ваш словарь</h4>
      <p>Сохранены: <strong>{percent(d.saved_tokens,d.content_tokens)}</strong> · На стадии повторения: <strong>{percent(d.review_tokens,d.content_tokens)}</strong></p>
      <progress aria-label="Доля вхождений слов на стадии повторения" value={d.review_tokens} max={d.content_tokens}/>
      <p className="muted small">Остальные слова не обязательно неизвестны вам. Совпадение лемм не подтверждает знание всех их значений.</p>
      {!compact && <>
        <h4>Грамматические показатели</h4>
        {d.grammar_candidates === null
          ? <p className="muted">{d.lang === "ko" ? "Распознаватель конструкций для корейского пока не подключён." : "Нет подходящих данных грамматического анализа."}</p>
          : <p>{d.grammar_candidates} распознанных конструкций ({Object.keys(d.grammar_types).length} типов); {d.grammar_per_100_words} на 100 слов. Обработано {d.grammar_paragraphs} абзацев из {d.sampled_paragraphs} в выборке.</p>}
        <p className="muted small">Частота конструкций и длина предложений — описательные показатели, а не оценка грамматического уровня.</p>
      </>}
    </>}
    <div className="book-actions">
      <Link to={`/books/${d.id}`}>Читать книгу</Link>
      {compact && <Link to={`/difficulty?book=${d.id}`}>Полная оценка</Link>}
    </div>
  </section>;
}

function BookReport({ id }: { id: number }) {
  const [data, setData] = useState<DifficultyReport | null>(null);
  const [error,setError] = useState("");
  const [attempt,setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setError(""); setData(null);
    api.bookDifficulty(id,controller.signal).then(result => {
      if (!controller.signal.aborted) setData(result);
    }).catch(e => { if (!controller.signal.aborted) setError(errMsg(e)); });
    return () => controller.abort();
  },[id, attempt]);
  if (error) return <><p className="error" role="alert">{error}</p><button className="btn" onClick={()=>setAttempt(a=>a+1)}>Повторить</button></>;
  return data ? <Assessment data={data}/> : <p role="status">Анализируем выборку книги…</p>;
}

function Recommendations({ initialLang }: {initialLang: Lang}) {
  const [lang,setLang] = useState<Lang>(initialLang);
  const [result,setResult] = useState<DifficultyRecommendations | null>(null);
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  const [request,setRequest] = useState(0);
  useEffect(() => {
    if (!request) return;
    const controller = new AbortController();
    setBusy(true); setError(""); setResult(null);
    api.recommendations(lang, controller.signal).then(data => {
      if (!controller.signal.aborted) setResult(data);
    }).catch(e => {
      if (!controller.signal.aborted) setError(errMsg(e));
    }).finally(() => { if (!controller.signal.aborted) setBusy(false); });
    return () => controller.abort();
  },[lang,request]);
  return <>
    <div className="stats-controls">
      <label>Язык книг<select value={lang} onChange={e=>{
        setLang(e.target.value as Lang); setRequest(0); setResult(null); setBusy(false); setError("");
      }}>{Object.entries(LANG_NAME).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
      <button className="btn primary" disabled={busy} onClick={()=>setRequest(n=>n+1)}>Подобрать книги</button>
    </div>
    <p className="muted small">Подбор по выборке недавно добавленных готовых личных и публичных книг выбранного языка. При равной доле слов на стадии повторения приоритет получают более короткие предложения.</p>
    {busy && <p role="status">Анализируем книги…</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {result && <>
      <p role="status">Проверено {result.considered} (максимум {result.limit}); недостаточно данных: {result.insufficient}.</p>
      {!result.has_review_evidence && result.books.length > 0 && <p>Нет совпадений со словами на стадии повторения. Порядок основан только на средней длине предложения.</p>}
      {!result.books.length && <p>Нет подходящих готовых книг с достаточным объёмом текста.</p>}
      {result.books.map(d=><Assessment key={d.id} data={d} compact/>)}
    </>}
  </>;
}

export default function Difficulty() {
  const [params] = useSearchParams();
  const raw = params.get("book");
  const id = Number(raw);
  const requestedLang = params.get("lang") as Lang | null;
  const initialLang = requestedLang && Object.prototype.hasOwnProperty.call(LANG_NAME, requestedLang) ? requestedLang : "ja";
  return <main className="page stats">
    <p><Link to="/">Библиотека</Link>{raw !== null && <> · <Link to="/difficulty">Подобрать книги</Link></>}</p>
    <h2>{raw === null ? "Подбор книг" : "Сложность книги"}</h2>
    <p className="muted small">Ориентировочная оценка по сохранённому разбору до 16 равномерно выбранных абзацев, без перевода и новой обработки. Не является подтверждением уровня владения языком.</p>
    {raw === null ? <Recommendations key={initialLang} initialLang={initialLang}/> :
      /^[1-9]\d*$/.test(raw) && Number.isSafeInteger(id) ? <BookReport key={id} id={id}/> : <p role="alert">Некорректный номер книги.</p>}
  </main>;
}
