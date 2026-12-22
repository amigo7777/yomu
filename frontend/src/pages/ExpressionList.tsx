import { useEffect, useState } from "react";
import { api, type ExpressionLookupIn, type ExpressionMatch } from "../api";
import { expressionsForResponse } from "../readerContext";

const LABEL = {
  idiom: "Идиома",
  collocation: "Устойчивое сочетание",
  phrasal_verb: "Фразовый глагол",
};

export function ExpressionList({ values }: { values: ExpressionMatch[] }) {
  if (!values.length) return null;
  return <section className="expression-list" aria-label="Устойчивые выражения">
    <h3>Устойчивые выражения</h3>
    <p className="muted small">Возможные значения целых выражений. Учитывайте контекст: буквальное употребление не исключено.</p>
    <ul className="notes">
      {values.map(v => <li key={v.id + ":" + v.start + ":" + v.end}>
        <div><b lang={v.source_lang}>{v.surface}</b> <span className="kind-badge">{LABEL[v.kind]}</span></div>
        {v.canonical !== v.surface && <div className="muted small">Словарная форма: <span lang={v.source_lang}>{v.canonical}</span></div>}
        <div lang={v.gloss_lang}>{v.gloss}</div>
      </li>)}
    </ul>
  </section>;
}

/** Separate optional source-only lookup; not a translation or an alignment. */
export function ExpressionLookup({ input }: { input: ExpressionLookupIn }) {
  const [values, setValues] = useState<ExpressionMatch[]>([]);
  const [failed, setFailed] = useState(false);
  const { lang, target_lang, text, source_start, source_end, offset_encoding } = input;
  useEffect(() => {
    const request = { lang, target_lang, text, source_start, source_end, offset_encoding };
    const controller = new AbortController();
    setValues([]);
    setFailed(false);
    api.expressions(request, controller.signal).then(result => {
      if (!controller.signal.aborted) setValues(expressionsForResponse(request, result));
    }).catch(() => {
      if (!controller.signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  }, [lang, target_lang, text, source_start, source_end, offset_encoding]);
  return failed ? <p className="muted small">Поиск устойчивых выражений недоступен.</p>
    : <ExpressionList values={values} />;
}
