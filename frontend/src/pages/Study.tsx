import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, AdaptivePlan, ApiError, errMsg, Lang, LANG_NAME, StudyQueue, StudyRating,
  TargetLang, TARGET_LANG_NAME, TARGET_LANGS } from "../api";

import { SpeechButton, useSpeechManager } from "../tts/SpeechUi";
import { spokenWord } from "../tts/speech";
import { PlanSummary, PlanReading, planStopMessage } from "./AdaptivePlan";

const ALL_TARGETS = Array.from(new Set(Object.values(TARGET_LANGS).flat()));
const RATINGS: { rating: StudyRating; label: string }[] = [
  { rating: "again", label: "Не помню" }, { rating: "hard", label: "Трудно" },
  { rating: "good", label: "Хорошо" }, { rating: "easy", label: "Легко" },
];

function localDate(iso: string) {
  return new Date(iso).toLocaleString("ru-RU", { dateStyle: "medium", timeStyle: "short" });
}

export default function Study({ adaptive = false }: {adaptive?: boolean}) {
  const speech = useSpeechManager();
  const [lang, setLang] = useState<Lang | "all">(adaptive ? "ja" : "all");
  const [target, setTarget] = useState<TargetLang | "all">(adaptive ? "ru" : "all");
  const [goal, setGoal] = useState(20);
  const [plan, setPlan] = useState<AdaptivePlan | null>(null);
  const [queue, setQueue] = useState<StudyQueue | null>(null);
  const [revealed, setRevealed] = useState(false);
  const [error, setError] = useState("");
  const [lastDue, setLastDue] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    if (adaptive && lang !== "all" && target !== "all") {
      const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
      api.adaptivePlan(lang, target, goal, tz, controller.signal)
        .then(data => {
          if (!controller.signal.aborted) {
            setPlan(data);
            setQueue(data.queue);
          }
        })
        .catch(e => { if (!controller.signal.aborted) setError(errMsg(e)); });
    } else {
      api.studyNext(lang === "all" ? undefined : lang, target === "all" ? undefined : target, controller.signal)
        .then(data => { if (!controller.signal.aborted) setQueue(data); })
        .catch(e => { if (!controller.signal.aborted) setError(errMsg(e)); });
    }
    return () => controller.abort();
  }, [lang, target, refresh, adaptive, goal]);

  function reload() {
    speech.stop();
    setQueue(null);
    setPlan(null);
    setRevealed(false);
    setError("");
    setRefresh(n => n + 1);
  }

  function changeSource(next: Lang | "all") {
    if (pending.current) return;
    setLang(next);
    if (next !== "all" && target !== "all" && !TARGET_LANGS[next].includes(target))
      setTarget(adaptive ? TARGET_LANGS[next][0] : "all");
    setLastDue(null);
    reload();
  }

  function changeTarget(next: TargetLang | "all") {
    if (pending.current) return;
    setTarget(next);
    setLastDue(null);
    reload();
  }

  async function rate(rating: StudyRating) {
    const card = queue?.card;
    if (!card || !revealed || pending.current) return;
    pending.current = true;
    speech.stop();
    setBusy(true);
    setError("");
    try {
      const result = await api.studyReview(card, rating);
      if (mounted.current) {
        setLastDue(result.due_at);
        reload();
      }
    } catch (e) {
      if (mounted.current) {
        // Even a lost response may have committed; force a fresh queue before retrying.
        setQueue(null);
        setPlan(null);
        setRevealed(false);
        setLastDue(null);
        setError(e instanceof ApiError && e.status === 409
          ? "Карточка уже изменилась. Обновите очередь." : errMsg(e));
      }
    } finally {
      pending.current = false;
      if (mounted.current) setBusy(false);
    }
  }

  const card = queue?.card;
  return <main className="page study-page">
    <div className="study-heading">
      <h2>{adaptive ? "Адаптивное занятие" : "Повторение слов"}</h2>
      <div className="actions">
        {adaptive ? <Link to="/study">Обычное повторение</Link> : <Link to="/study/adaptive">Адаптивное занятие</Link>}
        <Link to="/vocab">Мой словарь</Link>
      </div>
    </div>
    <div className="vocab-controls">
      <label>Язык оригинала
        <select value={lang} disabled={busy} onChange={e => changeSource(e.target.value as Lang | "all")}>
          {!adaptive && <option value="all">Все языки</option>}
          {Object.entries(LANG_NAME).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
      </label>
      <label>Язык перевода
        <select value={target} disabled={busy} onChange={e => changeTarget(e.target.value as TargetLang | "all")}>
          {!adaptive && <option value="all">Все языки</option>}
          {(lang === "all" ? ALL_TARGETS : TARGET_LANGS[lang]).map(id =>
            <option key={id} value={id}>{TARGET_LANG_NAME[id]}</option>)}
        </select>
      </label>
      {adaptive && <label>Дневная цель
        <select value={goal} disabled={busy} onChange={e => {
          if (!pending.current) { setGoal(Number(e.target.value)); reload(); }
        }}>
          {[10,20,40].map(n => <option key={n} value={n}>{n} ответов</option>)}
        </select>
      </label>}
    </div>
    {adaptive && <p className="muted small study-feedback">Цель относится к выбранной языковой паре. Расписание FSRS не меняется. Обычное повторение доступно без лимита плана.</p>}
    {plan && <PlanSummary plan={plan}/>}
    {queue && !adaptive && <div className="study-counts" aria-live="polite">
      <span><strong>{queue.due_count}</strong> к повторению</span>
      <span><strong>{queue.total}</strong> карточек всего</span>
    </div>}
    {lastDue && <p className="muted small study-feedback" role="status">Следующее повторение оценённой карточки: {localDate(lastDue)}</p>}
    {error ? <div className="card">
      <p className="error" role="alert">{error}</p>
      <button className="btn ghost" onClick={reload}>Обновить очередь</button>
    </div> : queue === null ? <p className="muted" role="status">Загрузка карточек…</p> : card ? (
      <section className="card study-card" aria-label="Учебная карточка">
        <div className="study-card-meta muted small">
          <span>{LANG_NAME[card.lang]} → {TARGET_LANG_NAME[card.target_lang]}</span>
          <span>{card.is_new ? "Новая" : "Повторение"}</span>
        </div>
        <div className="study-question">
          <div className="study-word" lang={card.lang}>{card.word}</div>
          {card.surface !== card.word && <div className="muted small">В тексте: <span lang={card.lang}>{card.surface}</span></div>}
          <div className="tts-row study-speech">
            <SpeechButton lang={card.lang} text={spokenWord(card.lang, card.word, card.surface, card.reading)}
              label="Озвучить слово" scope={card.review_token} disabled={busy} />
          </div>
        </div>
        {card.context && <div className="study-context">
          <span className="muted small">{card.book_id !== null ? "Контекст из книги" : "Сохранённый контекст"}</span>
          <p lang={card.lang}>{card.context}</p>
          <SpeechButton lang={card.lang} text={card.context} label="Озвучить контекст"
            scope={card.review_token} disabled={busy} />
        </div>}
        {plan?.pace === "consolidate" && !revealed && <p className="muted small study-feedback">Попробуйте вспомнить значение самостоятельно{card.context ? ", опираясь на исходный контекст" : ""}.</p>}
        {!revealed ? <button className="btn primary" onClick={() => setRevealed(true)}>Показать ответ</button> : <>
          <div className="study-answer">
            {card.reading && <div className="muted small">Чтение: {card.reading}</div>}
            <div className="study-translation" lang={card.target_lang}>{card.translation}</div>
            {card.trust === "auto" && <div className="muted small">Автоматический перевод, возможна неточность.</div>}
            {card.book_id !== null && <Link className="small" to={`/books/${card.book_id}`}>Открыть книгу</Link>}
          </div>
          <div className="study-ratings">
            {RATINGS.map(({rating, label}) => <button key={rating}
              className={rating === "good" ? "btn primary" : "btn ghost"}
              disabled={busy} onClick={() => rate(rating)}>{label}</button>)}
          </div>
          {busy && <p className="muted small" role="status">Сохраняем результат…</p>}
        </>}
      </section>
    ) : <section className="card study-empty">
      <h3>{plan ? planStopMessage(plan) : queue.total ? "На данный момент всё повторено" : "Нет карточек для выбранных языков"}</h3>
      {plan && queue.due_count > 0 && <p>В очереди остаются карточки. Можно продолжить в обычном режиме.</p>}
      {queue.next_due_at && <p>Следующее повторение: {localDate(queue.next_due_at)}</p>}
      {!queue.total && <p>Сохраните слово с переводом в личный словарь. Карточка появится автоматически.</p>}
      <div className="actions">
        <button className="btn ghost" onClick={reload}>Обновить очередь</button>
        <Link className="btn primary" to="/vocab">Перейти в словарь</Link>
        {plan && queue.due_count > 0 && <Link className="btn ghost" to="/study">Обычное повторение</Link>}
      </div>
    </section>}
    {plan && <PlanReading plan={plan}/>}
  </main>;
}
