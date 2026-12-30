import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, errMsg, GrammarEntry, Lang, LANG_NAME } from "../api";
import { filterGrammar, grammarUrl, resolveGrammarEntry } from "../grammarReference";
import { SpeechButton } from "../tts/SpeechUi";

const LANGS: Lang[] = ["ja", "ko", "en", "ru"];
const KINDS: Record<string, string> = {
  particle: "Частицы", auxiliary: "Вспомогательные формы", ending: "Окончания",
  suffix: "Суффиксы", article: "Артикли", pattern: "Конструкции",
};
const kindLabel = (kind: string) => KINDS[kind] ?? kind;

function Lesson({ entry, lang }: { entry: GrammarEntry; lang: Lang }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    if (window.matchMedia("(max-width: 700px)").matches) heading.current?.scrollIntoView({ block: "nearest" });
  }, [entry.reference_id]);
  return <section className="card grammar-lesson" aria-label="Статья справочника">
    <div className="grammar-lesson-heading">
      <h3 ref={heading} tabIndex={-1}>{entry.title}</h3>
      <Link to={grammarUrl(lang)} className="small">Закрыть статью</Link>
    </div>
    <div className="facts">
      <span className="kind-badge">{kindLabel(entry.kind)}</span>
      {entry.level && <span className="badge">{entry.level}</span>}
      <span className="muted small">{entry.review_status === "reviewed" ? "Проверено человеком" : "Справочная статья · не проверена редактором"}</span>
    </div>
    <p className="grammar-explanation">{entry.explanation}</p>
    {!!entry.forms?.length && <table className="grammar-forms">
      <caption>Формы конструкции</caption>
      <thead><tr><th scope="col">Форма</th><th scope="col">Нейтральная</th><th scope="col">Вежливая</th></tr></thead>
      <tbody>{entry.forms.map(form => <tr key={form.label}>
        <th scope="row">{form.label}</th><td lang={lang}>{form.plain}</td><td lang={lang}>{form.polite}</td>
      </tr>)}</tbody>
    </table>}
    {!!entry.examples.length && <div>
      <h3>Примеры</h3>
      <ul className="grammar-examples">
        {entry.examples.map((example, i) => <li key={i}>
          <div className="grammar-example-text" lang={lang}>{example.src}</div>
          {example.ru && <div className="muted">{example.ru}</div>}
          <SpeechButton lang={lang} text={example.src} label={`Озвучить пример ${i+1}`}
            scope={entry.reference_id} />
        </li>)}
      </ul>
    </div>}
  </section>;
}

function Catalog({ lang, selectedId }: { lang: Lang; selectedId: string | null }) {
  const [entries, setEntries] = useState<GrammarEntry[] | null>(null);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [level, setLevel] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setEntries(null);
    setError("");
    api.grammarCatalog(lang, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      if (result.lang !== lang || result.explanation_lang !== "ru" || !Array.isArray(result.entries))
        throw new Error("Справочник вернул данные другого языка.");
      setEntries(result.entries);
    }).catch(e => { if (!controller.signal.aborted) setError(errMsg(e)); });
    return () => controller.abort();
  }, [lang, retry]);
  if (error) return <section className="card"><p className="error" role="alert">{error}</p>
    <button className="btn ghost" onClick={() => setRetry(n => n+1)}>Повторить запрос</button></section>;
  if (!entries) return <p className="muted" role="status">Загружаю справочник…</p>;
  const categories = [...new Set(entries.map(e => e.kind))].sort((a,b) => kindLabel(a).localeCompare(kindLabel(b), "ru"));
  const levels = [...new Set(entries.map(e => e.level).filter((l): l is string => !!l))].sort((a,b) => b.localeCompare(a));
  const shown = filterGrammar(entries, query, category, level);
  const selected = resolveGrammarEntry(entries, selectedId);
  return <>
    <div className="grammar-filters">
      <label>Поиск по грамматике
        <input type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Конструкция, правило или пример" />
      </label>
      <label>Категория
        <select value={category} onChange={e => setCategory(e.target.value)}>
          <option value="">Все категории</option>
          {categories.map(kind => <option value={kind} key={kind}>{kindLabel(kind)}</option>)}
        </select>
      </label>
      <label>Уровень
        <select value={level} onChange={e => setLevel(e.target.value)}>
          <option value="">Все уровни</option>
          {levels.map(l => <option value={l} key={l}>{l}</option>)}
          <option value="none">Не указан</option>
        </select>
      </label>
    </div>
    <div className="grammar-layout">
      <section className="grammar-catalog" aria-label="Каталог правил">
        <p className="muted small" role="status">Найдено: {shown.length} из {entries.length}</p>
        {shown.length === 0 ? <p className="muted">По выбранным условиям ничего не найдено.</p> :
          <ul className="grammar-list">
            {shown.map(entry => <li key={entry.reference_id}>
              <Link to={grammarUrl(lang, entry.reference_id)}
                aria-current={selected?.reference_id === entry.reference_id ? "page" : undefined}
                className={selected?.reference_id === entry.reference_id ? "grammar-link on" : "grammar-link"}>
                <span>{entry.title}</span>
                {entry.level && <span className="badge">{entry.level}</span>}
              </Link>
            </li>)}
          </ul>}
      </section>
      <div className="grammar-detail">
        {selected ? <Lesson key={selected.reference_id} lang={lang} entry={selected}/> :
          <section className="card">
            {selectedId ? <p role="status">Статья по этой конструкции пока недоступна. Выберите другую из каталога.</p> :
              <p className="muted">Выберите правило, чтобы увидеть объяснение и примеры.</p>}
          </section>}
      </div>
    </div>
  </>;
}

export default function Grammar() {
  const [params, setParams] = useSearchParams();
  const raw = params.get("lang");
  const lang = LANGS.includes(raw as Lang) ? raw as Lang : "ja";
  return <main className="page grammar-page">
    <div>
      <h2>Грамматический справочник</h2>
      <p className="muted small">Правила и примеры с пояснениями на русском языке. Уровни, где указаны, ориентировочные.</p>
    </div>
    <label className="grammar-language">Изучаемый язык
      <select value={lang} onChange={e => setParams({lang:e.target.value})}>
        {LANGS.map(l => <option value={l} key={l}>{LANG_NAME[l]}</option>)}
      </select>
    </label>
    <Catalog key={lang} lang={lang} selectedId={params.get("entry")}/>
  </main>;
}
