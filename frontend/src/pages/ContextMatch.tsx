import type { CodepointRange, ContextLookupIn, ContextLookupOut, TargetLang } from "../api";
import { splitHighlight, suggestedMatch, validatedExpressions, type SourceSelection } from "../readerContext";
import { ExpressionList } from "./ExpressionList";

export type ContextState = {
  selection: SourceSelection;
  targetLang: TargetLang;
  phase: "translation" | "analysis" | "done" | "error";
  input?: ContextLookupIn;
  result?: ContextLookupOut;
  error?: string;
};

export function Highlight({ text, range, className }: {
  text: string; range: CodepointRange | null; className: string;
}) {
  const [before, marked, after] = splitHighlight(text, range);
  return <>{before}{marked && <mark className={className}>{marked}</mark>}{after}</>;
}

const REASONS: Record<string, string> = {
  embedding_busy: "Модель занята. Повторите чуть позже.",
  embedding_unavailable: "Модель сопоставления недоступна. Обычный перевод сохранён.",
  local_model_required: "Для сопоставления нужна локальная модель LaBSE.",
  alignment_scope_too_broad_or_partial: "Перевод объединяет несколько предложений или их части. Попробуйте перевод отдельного предложения.",
  alignment_required: "Не найдено выравнивание предложений. Переведите отдельное предложение.",
  invalid_alignment: "Границы выравнивания не совпадают с переводом.",
  unaligned_occurrence: "Для выбранного слова не найдено соответствующее предложение.",
  repeated_source_in_sentence: "Слово или фраза повторяется в предложении; точное соответствие неоднозначно.",
  repeated_lemma_in_sentence: "Слово повторяется в предложении; точное соответствие неоднозначно.",
  ambiguous_span_boundary: "Найдено несколько близких вариантов границ перевода.",
  small_span_margin: "Несколько вариантов перевода имеют близкие оценки.",
  low_span_similarity: "Недостаточно семантического сходства для подсветки.",
  no_competing_span: "Недостаточно вариантов для надёжной проверки границ.",
  no_target_spans: "В переводе нет подходящих фрагментов.",
  missing_translation: "Нет перевода для сопоставления.",
  reading_conflict: "Чтение конфликтует со словарными вариантами.",
  semantic_ranking_unavailable: "Не удалось оценить словарные варианты.",
  span_budget_exceeded: "Слишком длинный фрагмент перевода для сопоставления.",
  embedding_budget_exceeded: "Слишком длинный контекст для сопоставления.",
};

export function ContextMatch({ state, busy, onRetry, onClear }: {
  state: ContextState; busy: boolean; onRetry: () => void; onClear: () => void;
}) {
  const match = state.input && state.result ? suggestedMatch(state.input, state.result) : null;
  const expressions = state.input && state.result && state.selection.kind === "phrase"
    ? validatedExpressions(state.input.text, state.input.lang, state.input.target_lang, state.result.expressions,
      { start: state.input.source_start, end: state.input.source_end }) : [];
  const waiting = state.phase === "translation" || state.phase === "analysis";
  const reason = state.result?.reason ?? "";
  const message = state.phase === "translation" ? "Перевожу предложение для сопоставления…"
    : state.phase === "analysis" ? "Ищу соответствие в переводе…"
    : state.error ?? REASONS[reason] ?? (state.result?.status === "ambiguous"
      ? "Однозначное соответствие не найдено." : "Не удалось надёжно сопоставить выделение.");
  return (
    <section className="context-match" aria-label="Контекстное сопоставление" aria-live="polite">
      <div className="card-head">
        <b>Соответствие в контексте</b>
        <button className="linklike small" onClick={onClear}>Очистить</button>
      </div>
      <ExpressionList values={expressions} />
      {match ? (
        <>
          <div className="context-match-value" lang={state.targetLang}>{match.span.text}</div>
          {match.candidate ? (
            <div className="context-gloss">
              <div className="muted small">Предложенное словарное значение · {match.candidate.gloss_lang.toUpperCase()}</div>
              <div lang={match.candidate.gloss_lang}>{match.candidate.gloss}</div>
            </div>
          ) : state.selection.kind === "word" ? (
            <p className="muted small">Фрагмент найден, однозначное словарное значение не определено.</p>
          ) : null}
        </>
      ) : (
        <>
          <p className={state.phase === "error" ? "error small" : "muted small"}>{message}</p>
          {!waiting && <button className="btn ghost small" onClick={onRetry} disabled={busy}>Повторить</button>}
        </>
      )}
    </section>
  );
}
