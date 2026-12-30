import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, errMsg, Lang, LANG_NAME, StudyQueue, StudyRating,
  TargetLang, TARGET_LANG_NAME, TARGET_LANGS } from "../api";

import { SpeechButton, useSpeechManager } from "../tts/SpeechUi";
import { spokenWord } from "../tts/speech";

const ALL_TARGETS = Array.from(new Set(Object.values(TARGET_LANGS).flat()));
const RATINGS: { rating: StudyRating; label: string }[] = [
  { rating: "again", label: "Не помню" }, { rating: "hard", label: "Трудно" },
  { rating: "good", label: "Хорошо" }, { rating: "easy", label: "Легко" },
];

function localDate(iso: string) {
  return new Date(iso).toLocaleString("ru-RU", { dateStyle: "medium", timeStyle: "short" });
}

export default function Study() {
  const speech = useSpeechManager();
  const [lang, setLang] = useState<Lang | "all">("all");
  const [target, setTarget] = useState<TargetLang | "all">("all");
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
    api.studyNext(lang === "all" ? undefined : lang, target === "all" ? undefined : target, controller.signal)
      .then(data => { if (!controller.signal.aborted) setQueue(data); })
      .catch(e => { if (!controller.signal.aborted) setError(errMsg(e)); });
    return () => controller.abort();
  }, [lang, target, refresh]);

  function reload() {
    speech.stop();
    setQueue(null);
    setRevealed(false);
    setError("");
    setRefresh(n => n + 1);
  }

  function changeSource(next: Lang | "all") {
    if (pending.current) return;
    setLang(next);
    if (next !== "all" && target !== "all" && !TARGET_LANGS[next].includes(target)) setTarget("all");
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
      <h2>Повторение слов</h2>
      <Link to="/vocab">Мой словарь</Link>
    </div>
    <div className="vocab-controls">
      <label>Язык оригинала
        <select value={lang} disabled={busy} onChange={e => changeSource(e.target.value as Lang | "all")}>
          <option value="all">Все языки</option>
          {Object.entries(LANG_NAME).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
      </label>
      <label>Язык перевода
        <select value={target} disabled={busy} onChange={e => changeTarget(e.target.value as TargetLang | "all")}>
          <option value="all">Все языки</option>
          {(lang === "all" ? ALL_TARGETS : TARGET_LANGS[lang]).map(id =>
            <option key={id} value={id}>{TARGET_LANG_NAME[id]}</option>)}
        </select>
      </label>
    </div>
    {queue && <div className="study-counts" aria-live="polite">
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
      <h3>{queue.total ? "На данный момент всё повторено" : "Нет карточек для выбранных языков"}</h3>
      {queue.next_due_at && <p>Следующее повторение: {localDate(queue.next_due_at)}</p>}
      {!queue.total && <p>Сохраните слово с переводом в личный словарь. Карточка появится автоматически.</p>}
      <div className="actions">
        <button className="btn ghost" onClick={reload}>Обновить очередь</button>
        <Link className="btn primary" to="/vocab">Перейти в словарь</Link>
      </div>
    </section>}
  </main>;
}
