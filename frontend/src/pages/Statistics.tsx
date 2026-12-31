import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, errMsg, LANG_NAME, Stats } from "../api";

const labels = {new:"Новые", learning:"Обучение", review:"Повторение", relearning:"Переучивание", unknown:"Без стадии"};
const dateLabel = (iso: string) => new Date(iso+"T12:00:00Z").toLocaleDateString("ru", {day:"numeric",month:"short",timeZone:"UTC"});

function Report({query}: {query:string}) {
  const [data,setData] = useState<Stats>();
  const [error,setError] = useState("");
  const [attempt,retry] = useState(0);
  const [selected,select] = useState<number>();
  useEffect(() => {
    const controller = new AbortController();
    api.statistics(query,controller.signal).then(result => {
      if (!controller.signal.aborted) setData(result);
    }).catch(e => { if (!controller.signal.aborted) setError(errMsg(e)); });
    return () => controller.abort();
  },[query,attempt]);
  if (error) return <div role="alert">{error} <button className="btn ghost" onClick={()=>{setError(""); retry(attempt+1);}}>Повторить</button></div>;
  if (!data) return <p role="status">Загружаю статистику…</p>;
  const {days,stages,books} = data;
  const sum = (key:"added"|"reviews"|"recalled") => days.reduce((n,d)=>n+d[key],0);
  const reviews = sum("reviews");
  const success = reviews ? Math.round(100*sum("recalled")/reviews)+"%" : "—";
  const index = selected ?? days.length-1;
  const day = days[index];
  const max = Math.max(1,...days.map(d=>d.added+d.reviews));
  const offset = (new Date(days[0].date+"T00:00:00Z").getUTCDay()+6)%7;
  return <>
    <section className="card">
      <h3>Активность за период</h3>
      <div className="stats-grid">
        {[[sum("added"),"Новых записей"],[reviews,"Ответов"],[success,"Вспомнил"],[days.filter(d=>d.added+d.reviews).length,"Активных дней"]].map(([n,label])=>
          <div key={label}><strong>{n}</strong>{label}</div>)}
      </div>
      <p className="muted small">«Вспомнил» учитывает все оценки, кроме «Снова». Дни активности включают добавления в словарь и ответы.</p>
      <div className="stats-calendar">
        {["Пн","Вт","Ср","Чт","Пт","Сб","Вс"].map(d=><span key={d}>{d}</span>)}
        {days.map((d,i)=><button key={d.date} aria-pressed={i===index} onClick={()=>select(i)}
          style={{gridColumnStart:i===0?offset+1:undefined,backgroundColor:"color-mix(in srgb, var(--accent) "+(d.reviews+d.added?12+25*(d.reviews+d.added)/max:0)+"%, var(--paper))"}}
          aria-label={dateLabel(d.date)+", добавлено "+d.added+", ответов "+d.reviews}>
          {d.date.endsWith("-01") || !i ? dateLabel(d.date) : Number(d.date.slice(-2))}
        </button>)}
      </div>
      <p role="status">{dateLabel(day.date)} · Добавлено {day.added} · Ответов {day.reviews} · Вспомнил {day.recalled}</p>
      <p className="muted small">Чем насыщеннее цвет, тем больше действий. История учитывает сохранившиеся записи и оценки.</p>
    </section>
    <section className="card">
      <h3>Словарь и карточки сейчас</h3>
      <div className="stats-grid">
        <div><strong>{data.saved}</strong>Записей в словаре</div>
        <div><strong>{data.studied}</strong>Слов на повторении</div>
        <div><strong>{data.due}</strong>Карточек к занятию</div>
      </div>
      <p className="small muted">Слово учитывается один раз, если хотя бы одна его карточка на стадии повторения. Переводы на разные языки образуют отдельные карточки.</p>
      {(Object.keys(labels) as Array<keyof typeof labels>).map(k=>k==="unknown" && !stages[k]?null:
        <div className="stats-stage" key={k}>{labels[k]}<progress aria-label={labels[k]} value={stages[k]} max={Math.max(1,...Object.values(stages))}/>{stages[k]}</div>)}
      <Link to={data.due?"/study":"/vocab"}>{data.due?"К повторению":"В словарь"}</Link>
    </section>
    <section className="card">
      <h3>Прогресс чтения</h3>
      {!books.length && <p>Выберите слово в книге и нажмите «Прочитано до этого абзаца».</p>}
      {books.map(b=><div key={b.id}><Link to={"/books/"+b.id}>{b.title}</Link>
        <p className="small">Абзац {b.paragraph} из {b.total} · {Math.floor(100*b.paragraph/b.total)}%</p>
        <progress aria-label={b.title} value={b.paragraph} max={b.total}/></div>)}
    </section>
  </>;
}

export default function Statistics() {
  const [lang,setLang] = useState("");
  const [days,setDays] = useState("30");
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const query = new URLSearchParams({days,tz});
  if (lang) query.set("lang",lang);
  return <main className="page stats">
    <h2>Статистика</h2>
    <div className="stats-controls">
      <label>Изучаемый язык<select value={lang} onChange={e=>setLang(e.target.value)}>
        <option value="">Все языки</option>
        {Object.entries(LANG_NAME).map(([k,v])=><option key={k} value={k}>{v}</option>)}
      </select></label>
      <label>Период активности<select value={days} onChange={e=>setDays(e.target.value)}>
        {["7","30","90"].map(n=><option key={n} value={n}>{n} дней</option>)}
      </select></label>
    </div>
    <Report key={query.toString()} query={query.toString()}/>
  </main>;
}
