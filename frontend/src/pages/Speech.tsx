import { LANG_NAME } from "../api";
import { SpeechButton, useSpeech } from "../tts/SpeechUi";
import { SPEECH_LANGUAGES, chooseVoice, voicesFor } from "../tts/speech";
import type { Lang } from "../api";

const EXAMPLES: Record<Lang, string> = {
  ja: "今日は本を読みます。", ko: "오늘은 책을 읽어요.",
  en: "Today I will read a book.", ru: "Сегодня я буду читать книгу.",
};

export default function Speech() {
  const { manager, state } = useSpeech();
  return <main className="page speech-page">
    <div>
      <h2>Озвучивание</h2>
      <p className="muted small">Используются только локальные голоса вашего устройства. Текст не отправляется сервису озвучивания Yomu или облачному голосу.</p>
    </div>
    {!state.supported && <section className="card">
      <p className="error" role="status">Этот браузер не поддерживает синтез речи.</p>
    </section>}
    <section className="card">
      <label className="tts-rate">Скорость речи
        <span className="tts-rate-control">
          <input type="range" min="0.5" max="1.5" step="0.1" value={state.settings.rate}
            disabled={!state.supported} onChange={e => manager.setRate(Number(e.target.value))} />
          <output>{state.settings.rate.toFixed(1)}×</output>
        </span>
      </label>
    </section>
    <section className="card speech-voices">
      <div className="study-heading">
        <h3>Голоса по языкам</h3>
        <button type="button" className="btn ghost small" onClick={manager.refresh} disabled={!state.supported}>Обновить список</button>
      </div>
      {SPEECH_LANGUAGES.map(lang => {
        const voices = voicesFor(state.voices, lang);
        const preferred = state.settings.voiceIds[lang];
        const automatic = chooseVoice(voices, lang);
        const validPreference = voices.some(v => v.id === preferred);
        return <div className="speech-voice" key={lang}>
          <label>Голос · {LANG_NAME[lang]}
            <select value={validPreference ? preferred : ""} disabled={!voices.length}
              onChange={e => manager.setVoice(lang, e.target.value)}>
              <option value="">{automatic ? `Автоматически — ${automatic.name}` : "Нет локального голоса"}</option>
              {voices.map(v => <option value={v.id} key={v.id}>{v.name} ({v.lang})</option>)}
            </select>
          </label>
          {!voices.length ? <p className="muted small">Установите голос этого языка в настройках речи операционной системы и обновите список.</p> :
            <div className="tts-row">
              <span className="muted small" lang={lang}>{EXAMPLES[lang]}</span>
              <SpeechButton lang={lang} text={EXAMPLES[lang]} label={`Проверить голос · ${LANG_NAME[lang]}`} compact />
            </div>}
          {preferred && !validPreference && voices.length > 0 && <p className="muted small">Сохранённый голос недоступен. Используется другой локальный голос того же языка.</p>}
        </div>;
      })}
    </section>
  </main>;
}
