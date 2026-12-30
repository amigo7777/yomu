import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, errMsg, Lang, LANG_NAME, TargetLang, TARGET_LANG_NAME, TARGET_LANGS, VocabItem, VocabTranslation } from "../api";

import { SpeechButton } from "../tts/SpeechUi";
import { spokenWord } from "../tts/speech";

const TRUST_LABEL = { curated: "Справочник", dictionary: "Словарь", auto: "Автоматически, возможна неточность" };
const ALL_TARGETS = Array.from(new Set(Object.values(TARGET_LANGS).flat()));

function vocabSpeech(item: VocabItem): string {
  const readings = new Set(item.translations
    .filter(value => value.surface === item.word && value.reading)
    .map(value => spokenWord(item.lang, item.word, value.surface, value.reading)));
  return readings.size === 1 ? [...readings][0] : item.word;
}

function Value({ value, lang, busy, onRemove }: {
  value: VocabTranslation; lang: Lang; busy: boolean; onRemove: () => void;
}) {
  return <div className="vocab-value">
    <div className="vocab-value-heading">
      <span className="badge">{TARGET_LANG_NAME[value.target_lang]}</span>
      {value.kind === "name" && <span className="muted small">Чтение кириллицей</span>}
      {value.kind === "legacy" && <span className="muted small">Старая запись · язык значения не подтверждён</span>}
      {value.trust && <span className={"trust " + value.trust}>{TRUST_LABEL[value.trust]}</span>}
      <button className="btn ghost small" disabled={busy} onClick={onRemove}
        title="Удалить значение и его историю повторений" aria-label={`Убрать значение · ${TARGET_LANG_NAME[value.target_lang]}`}>Убрать значение</button>
    </div>
    {value.translation ? <div className="vocab-translation" lang={value.translation_lang ?? ""}>{value.translation}</div>
      : <div className="muted small">Без перевода</div>}
    {value.reading && value.reading !== value.surface && <div className="muted small">Чтение: {value.reading}</div>}
    {value.context && <div className="vocab-context-block">
      <div className="muted small vocab-context" lang={lang}>{value.context}</div>
      <SpeechButton lang={lang} text={value.context} label="Озвучить контекст" disabled={busy} />
    </div>}
    {value.book_id !== null && <Link className="small" to={`/books/${value.book_id}`}>Открыть книгу</Link>}
  </div>;
}

export default function Vocab() {
  const [items, setItems] = useState<VocabItem[] | null>(null);
  const [filter, setFilter] = useState<Lang | "all">("all");
  const [target, setTarget] = useState<TargetLang | "all">("all");
  const [search, setSearch] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.vocab().then(xs => {
      if (!cancelled) setItems(xs);
    }).catch(e => { if (!cancelled) setError(errMsg(e)); });
    return () => { cancelled = true; };
  }, []);

  function changeSource(next: Lang | "all") {
    setFilter(next);
    // Keep a compatible selection; otherwise show all targets for the new source.
    setTarget(previous => next === "all" || previous === "all" || TARGET_LANGS[next].includes(previous)
      ? previous : "all");
  }

  async function remove(id: number, targetLang?: TargetLang) {
    if (busy !== null) return;
    if (targetLang === undefined && !window.confirm("Удалить слово, все сохранённые значения и их историю повторений?")) return;
    setBusy(id);
    setError("");
    try {
      if (targetLang) {
        await api.removeVocabTranslation(id, targetLang);
        setItems(xs => xs?.map(x => x.id === id
          ? {...x, translations: x.translations.filter(v => v.target_lang !== targetLang)} : x)
          .filter(x => x.translations.length > 0) ?? null);
      } else {
        await api.removeVocab(id);
        setItems(xs => xs?.filter(x => x.id !== id) ?? null);
      }
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setBusy(null);
    }
  }

  const query = search.trim().toLocaleLowerCase();
  const shown = (items ?? []).filter(i => filter === "all" || i.lang === filter)
    .map(i => ({...i, translations: i.translations.filter(v => target === "all" || v.target_lang === target)}))
    .filter(i => i.translations.length > 0 && (!query || [i.word, i.surface, i.reading,
      ...i.translations.flatMap(v => [v.translation, v.reading, v.surface])].some(x => x?.toLocaleLowerCase().includes(query))));

  return (
    <main className="page">
      <div className="study-heading"><h2>Мой словарь</h2><Link className="btn primary" to="/study">Повторять слова</Link></div>
      <div className="vocab-filters">
        <div className="vocab-source-filter">
          <span id="vocab-source-label" className="vocab-filter-label">Язык оригинала</span>
          <div className="tabs" role="tablist" aria-labelledby="vocab-source-label">
            {(["all", "ja", "ko", "en", "ru"] as const).map(f => (
              <button key={f} role="tab" aria-selected={filter === f} className={filter === f ? "on" : ""} onClick={() => changeSource(f)}>
                {f === "all" ? "Все" : LANG_NAME[f]}
              </button>
            ))}
          </div>
        </div>
        <div className="vocab-controls">
          <label>Язык перевода
            <select value={target} onChange={e => setTarget(e.target.value as TargetLang | "all")}>
              <option value="all">Все языки</option>
              {(filter === "all" ? ALL_TARGETS : TARGET_LANGS[filter]).map(l => <option key={l} value={l}>{TARGET_LANG_NAME[l]}</option>)}
            </select>
          </label>
          <label>Поиск по словарю
            <input type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Слово или значение" />
          </label>
        </div>
      </div>
      {error && <p className="error">{error}</p>}
      {items === null ? (
        !error && <p className="muted">Загрузка…</p>
      ) : shown.length === 0 ? (
        <p className="muted">{items.length === 0 ? "Пока пусто. Нажмите на слово в книге и выберите «Сохранить в словарь»." : "По выбранным условиям ничего не найдено."}</p>
      ) : (
        <ul className="vocab">
          {shown.map(v => (
            <li key={v.id} className="vocab-entry">
              <div className="vocab-entry-heading">
                <div>
                  <span className="vocab-word" lang={v.lang}>{v.word}</span>
                  <span className="muted small"> · {LANG_NAME[v.lang]}</span>
                  <SpeechButton lang={v.lang} text={vocabSpeech(v)} label={`Озвучить слово ${v.word}`} compact disabled={busy !== null}
                    scope={target} />
                </div>
                <button className="btn ghost small" disabled={busy !== null}
                  onClick={() => remove(v.id)} aria-label={`Удалить слово ${v.word}`}>Удалить слово</button>
              </div>
              {v.translations.map(value => <Value key={value.target_lang} value={value} lang={v.lang}
                busy={busy !== null} onRemove={() => remove(v.id, value.target_lang)} />)}
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
