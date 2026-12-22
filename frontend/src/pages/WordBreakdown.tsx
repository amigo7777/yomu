import { useEffect, useState } from "react";
import { api, ExpressionMatch, Lang, TranslateOut, WordMeaning } from "../api";
import type { TextRequest } from "../readerContext";
import { validMeaningsPage } from "../wordMeanings";
import { validatedExpressions } from "../readerContext";
import { ExpressionList } from "./ExpressionList";

function Meaning({ value }: { value: WordMeaning }) {
  if (!value.text || !value.lang) return <div className="muted small">{value.source === "busy" ? "Модель занята. Попробуйте позже." : "Значение не найдено"}</div>;
  const labels = {
    grammar: "Грамматика", name: "Приблизительное чтение",
    context: "По контексту, предположительно",
    dictionary: value.source === "enrichment" ? "Словарное обогащение" : "Словарное значение",
    auto: "Автоперевод слова", unavailable: "",
  };
  return <div className="word-meaning">
    <div lang={value.lang}>{value.text}</div>
    <div className="muted small">{labels[value.kind]}</div>
  </div>;
}

export default function WordBreakdown({ req, tr, lang }: { req: TextRequest; tr: TranslateOut; lang: Lang }) {
  const [values, setValues] = useState<WordMeaning[]>([]);
  const [expressions, setExpressions] = useState<ExpressionMatch[]>([]);
  const [offset, setOffset] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [next, setNext] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!tr.words.length) return;
    const controller = new AbortController();
    setLoading(true);
    setFailed(false);
    api.wordMeanings({ lang, target_lang: req.targetLang, text: req.text, translation: tr.translation,
      alignment: tr.alignment ?? null, offset }, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      if (!validMeaningsPage(result, tr.words, lang, req.targetLang, offset)) {
        throw new Error("Word meanings do not match translation");
      }
      setValues(previous => [...previous.slice(0, offset), ...result.words]);
      if (offset === 0) setExpressions(validatedExpressions(req.text, lang, req.targetLang, result.expressions));
      setNext(result.next_offset);
    }).catch(() => {
      if (!controller.signal.aborted) setFailed(true);
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [lang, req.text, req.targetLang, tr, offset, attempt]);

  return <details open>
    <summary>Разбор по словам</summary>
    <ExpressionList values={expressions} />
    {loading && <p className="muted small" role="status">Загружаю значения слов…</p>}
    {failed && <div>
      <p className="muted small">Значения слов недоступны. Морфологический разбор сохранён.</p>
      <button className="btn ghost small" onClick={() => setAttempt(n => n + 1)}>Повторить загрузку значений</button>
    </div>}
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
          {values[i] && <Meaning value={values[i]} />}
          {(w.parts.length > 1 || ((lang === "en" || lang === "ru") && w.parts.some(p => p.label !== w.pos))) && (
            <ul className="parts">
              {w.parts.map((p, j) => <li key={j}><b lang={lang}>{p.form}</b> — {p.label}</li>)}
            </ul>
          )}
        </li>
      ))}
    </ul>
    {!loading && !failed && values.slice(offset, offset+32).some(v => v.source === "busy") &&
      <button className="btn ghost small" onClick={() => setAttempt(n => n + 1)}>Повторить поиск значений</button>}
    {!loading && !failed && next !== null &&
      <button className="btn ghost small" onClick={() => {setLoading(true); setOffset(next);}}>Загрузить ещё значения ({values.length}/{tr.words.length})</button>}
  </details>;
}
