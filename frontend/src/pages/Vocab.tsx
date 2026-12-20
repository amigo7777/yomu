import { useEffect, useState } from "react";
import { api, errMsg, Lang, LANG_NAME, VocabItem } from "../api";

export default function Vocab() {
  const [items, setItems] = useState<VocabItem[] | null>(null);
  const [filter, setFilter] = useState<Lang | "all">("all");
  const [error, setError] = useState("");

  useEffect(() => {
    api.vocab().then(setItems).catch((e) => setError(errMsg(e)));
  }, []);

  async function remove(id: number) {
    try {
      await api.removeVocab(id);
      setItems((xs) => (xs ? xs.filter((x) => x.id !== id) : xs));
    } catch (e) {
      setError(errMsg(e));
    }
  }

  const shown = (items ?? []).filter((i) => filter === "all" || i.lang === filter);

  return (
    <main className="page">
      <h2>Мой словарь</h2>
      <div className="tabs" role="tablist">
        {(["all", "ja", "ko", "en", "ru"] as const).map((f) => (
          <button key={f} role="tab" aria-selected={filter === f} className={filter === f ? "on" : ""} onClick={() => setFilter(f)}>
            {f === "all" ? "Все" : LANG_NAME[f]}
          </button>
        ))}
      </div>
      {error && <p className="error">{error}</p>}
      {items === null ? (
        <p className="muted">Загрузка…</p>
      ) : shown.length === 0 ? (
        <p className="muted">Пока пусто. Нажмите на слово в книге и выберите «Сохранить в словарь».</p>
      ) : (
        <ul className="vocab">
          {shown.map((v) => (
            <li key={v.id}>
              <div>
                <span className="vocab-word" lang={v.lang}>{v.word}</span>
                {v.reading && v.reading !== v.word && <span className="muted"> · {v.reading}</span>}
                <div lang={v.lang === "ru" ? "en" : "ru"}>{v.lang === "ru" && v.translation && <span className="muted small">EN: </span>}{v.translation}</div>
                {v.context && <div className="muted small" lang={v.lang}>{v.context}</div>}
              </div>
              <button className="btn ghost small" onClick={() => remove(v.id)}>Убрать</button>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
