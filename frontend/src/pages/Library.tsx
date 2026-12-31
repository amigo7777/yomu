import { FormEvent, useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, Book, errMsg, Lang, LANG_NAME } from "../api";

const STATUS: Record<Book["status"], string> = {
  pending: "В очереди",
  processing: "Обрабатывается",
  ready: "Готова",
  failed: "Ошибка",
};
const VIS: Record<Book["visibility"], string> = {
  private: "Только я",
  unlisted: "По ссылке",
  public: "Публичная",
};

function BookRow({ b, onChange }: { b: Book; onChange: () => void }) {
  const [err, setErr] = useState("");
  async function setVis(v: Book["visibility"]) {
    try {
      await api.patchBook(b.id, { visibility: v });
      onChange();
    } catch (e) {
      setErr(errMsg(e));
    }
  }
  async function remove() {
    if (!confirm(`Удалить «${b.title}»?`)) return;
    try {
      await api.deleteBook(b.id);
      onChange();
    } catch (e) {
      setErr(errMsg(e));
    }
  }
  return (
    <li className="book">
      <div className="book-main">
        {b.status === "ready" ? <Link to={`/books/${b.id}`} className="book-title">{b.title}</Link> : <span className="book-title">{b.title}</span>}
        <div className="muted small">
          {LANG_NAME[b.lang]} · {STATUS[b.status]}
          {b.status === "ready" && ` · ${b.paragraphs_count} абз.`}
        </div>
        {b.status === "ready" && <Link className="small" to={`/difficulty?book=${b.id}`}>Оценить сложность</Link>}
        {b.status === "failed" && <p className="error small">{b.error}</p>}
        {err && <p className="error small">{err}</p>}
      </div>
      {b.is_owner && (
        <div className="book-actions">
          <label className="inline small">
            Доступ
            <select value={b.visibility} onChange={(e) => setVis(e.target.value as Book["visibility"])}>
              {(Object.keys(VIS) as Book["visibility"][]).map((k) => (
                <option key={k} value={k}>{VIS[k]}</option>
              ))}
            </select>
          </label>
          <button className="btn ghost small" onClick={remove}>Удалить</button>
        </div>
      )}
    </li>
  );
}

export default function Library() {
  const [mine, setMine] = useState<Book[]>([]);
  const [pub, setPub] = useState<Book[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [lang, setLang] = useState<Lang>("ja");
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [m, p] = await Promise.all([api.books(), api.publicBooks()]);
      setMine(m);
      setPub(p.filter((b) => !b.is_owner));
    } catch (e) {
      setError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const working = mine.some((b) => b.status === "pending" || b.status === "processing");
  useEffect(() => {
    if (!working) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [working, load]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      await api.upload(file, lang, title);
      setFile(null);
      setTitle("");
      (e.target as HTMLFormElement).reset();
      await load();
    } catch (err) {
      setError(errMsg(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="page">
      <section>
        <h2>Загрузить книгу</h2>
        <form onSubmit={submit} className="upload">
          <label>
            Файл (PDF, EPUB или TXT)
            <input type="file" accept=".pdf,.epub,.txt" onChange={(e) => setFile(e.target.files?.[0] ?? null)} required />
          </label>
          <label>
            Язык книги
            <select value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
              <option value="ja">Японский</option>
              <option value="ko">Корейский</option>
              <option value="en">Английский</option>
              <option value="ru">Русский</option>
            </select>
          </label>
          <label>
            Название <span className="muted">(необязательно)</span>
            <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} />
          </label>
          <button className="btn primary" disabled={busy || !file}>{busy ? "Загружаю…" : "Загрузить"}</button>
        </form>
        <p className="muted small">В PDF должен быть текстовый слой: сканы без распознавания пока не поддерживаются.</p>
        {error && <p className="error" role="alert">{error}</p>}
      </section>

      <section>
        <h2>Мои книги</h2>
        <p><Link to="/difficulty">Подобрать книги по моему словарю</Link></p>
        {mine.length === 0 ? (
          <p className="muted">Здесь появятся загруженные книги. Выберите файл выше, чтобы начать.</p>
        ) : (
          <ul className="books">{mine.map((b) => <BookRow key={b.id} b={b} onChange={load} />)}</ul>
        )}
      </section>

      {pub.length > 0 && (
        <section>
          <h2>Публичные книги</h2>
          <ul className="books">{pub.map((b) => <BookRow key={b.id} b={b} onChange={load} />)}</ul>
        </section>
      )}
    </main>
  );
}
