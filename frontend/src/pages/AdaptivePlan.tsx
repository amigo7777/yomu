import { Link } from "react-router-dom";
import { AdaptivePlan } from "../api";

const PACE: Record<AdaptivePlan["pace"], string> = {
  cautious: "Начальный режим: пока мало ответов на повторения. Добавляем новые слова понемногу.",
  consolidate: "Закрепление: за последние семь дней доля ответов «Не помню» превысила 30%. Новые карточки пока отложены.",
  steady: "Обычная нагрузка: продолжаем повторения и постепенно добавляем новые слова.",
  expand: "Расширение: последние повторения проходят успешно. Можно добавить больше новых слов.",
};

export function PlanSummary({ plan }: {plan: AdaptivePlan}) {
  const ratio = plan.repeat_attempts
    ? Math.round(100 * plan.recalled / plan.repeat_attempts) + "%" : "—";
  return <section className="card adaptive-plan" aria-label="Учебный план">
    <h3>План на {plan.local_date.split("-").reverse().join(".")}</h3>
    <p role="status"><strong>{plan.answers_today} из {plan.goal}</strong> ответов за день</p>
    <progress aria-label="Выполнение дневной цели" value={Math.min(plan.goal,plan.answers_today)} max={plan.goal}/>
    <div className="study-counts">
      <span><strong>{plan.planned_reviews}</strong> повторений в плане</span>
      <span><strong>{plan.planned_new}</strong> новых карточек в плане</span>
    </div>
    <p className="small">{PACE[plan.pace]}</p>
    <p className="small">Ответы без «Не помню» за 7 дней: {ratio} ({plan.recalled} из {plan.repeat_attempts}). Первые ответы на новые карточки не учитываются.</p>
    <p className="muted small">Новых сегодня: {plan.new_today}. Лимит: {plan.new_daily_limit}. Доступно сейчас: {plan.due_reviews} повторений и {plan.due_new} новых. План обновляется после каждого ответа.</p>
  </section>;
}

export function PlanReading({ plan }: {plan: AdaptivePlan}) {
  return <section className="card adaptive-plan">
    <h3>Практика чтения</h3>
    {plan.reading ? <>
      <Link to={`/books/${plan.reading.id}`}>{plan.reading.title}</Link>
      <p className="small">Отмечено прочитанным до абзаца {plan.reading.paragraph} из {plan.reading.total}.</p>
    </> : <p className="small">Подберите книгу выбранного языка по своему словарю.</p>}
    <Link to={`/difficulty?lang=${plan.lang}`}>Подобрать книги по моему словарю</Link>
  </section>;
}

export function planStopMessage(plan: AdaptivePlan): string {
  switch(plan.action) {
    case "goal_met": return "Дневная цель выполнена";
    case "new_limit": return "Новые карточки пока отложены";
    case "nothing_due": return "На данный момент всё повторено";
    case "empty": return "Нет карточек для выбранных языков";
    default: return "Очередь изменилась";
  }
}
