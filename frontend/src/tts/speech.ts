import type { Lang } from "../api";

export const SPEECH_LANGUAGES: readonly Lang[] = ["ja", "ko", "en", "ru"];
export const SPEECH_LOCALES: Record<Lang, string> = { ja: "ja-JP", ko: "ko-KR", en: "en-US", ru: "ru-RU" };
export const MAX_SPEECH_LENGTH = 1000;
const STORAGE_KEY = "yomu.tts.v1";

export type Voice = { id: string; name: string; lang: string; isDefault: boolean };
export type SpeechSettings = { rate: number; voiceIds: Partial<Record<Lang, string>> };
type Callbacks = { end: () => void; error: () => void };

/** Providers must offer only local voices. There is deliberately no silent network fallback. */
export interface SpeechProvider {
  voices(): Voice[];
  onVoicesChanged(listener: () => void): () => void;
  speak(text: string, voice: Voice, rate: number, callbacks: Callbacks): void;
  stop(): void;
}
type StorageLike = Pick<Storage, "getItem" | "setItem">;

function validRate(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0.5 && value <= 1.5;
}
export function loadSettings(storage?: StorageLike): SpeechSettings {
  const result: SpeechSettings = { rate: 1, voiceIds: {} };
  try {
    const saved = JSON.parse(storage?.getItem(STORAGE_KEY) ?? "null");
    if (validRate(saved?.rate)) result.rate = saved.rate;
    for (const lang of SPEECH_LANGUAGES) {
      const id = saved?.voiceIds?.[lang];
      if (typeof id === "string" && id.length > 0) result.voiceIds[lang] = id;
    }
  } catch { /* Corrupt or unavailable browser storage is non-fatal. */ }
  return result;
}

export function voicesFor(voices: readonly Voice[], lang: Lang): Voice[] {
  return voices.filter(v => v.lang.toLowerCase().split("-")[0] === lang);
}
export function chooseVoice(voices: readonly Voice[], lang: Lang, preferred?: string): Voice | null {
  const matches = voicesFor(voices, lang);
  const desired = SPEECH_LOCALES[lang].toLowerCase();
  return matches.find(v => v.id === preferred) ??
    matches.find(v => v.lang.toLowerCase() === desired && v.isDefault) ??
    matches.find(v => v.lang.toLowerCase() === desired) ??
    matches.find(v => v.isDefault) ?? matches[0] ?? null;
}

/** A reading may describe an inflected surface instead of the displayed lemma.
 * Use only kana for the same form; never speak romanization or Cyrillic as Japanese/Korean. */
export function spokenWord(lang: Lang, word: string, surface: string, reading?: string | null): string {
  if (lang !== "ja" || word !== surface || !reading) return word;
  const kana = reading.trim().normalize("NFKC");
  return /^[\p{Script=Hiragana}\p{Script=Katakana}ー・\u3099\u309a]+$/u.test(kana) ? kana : word;
}

export type SpeechState = {
  supported: boolean;
  voices: readonly Voice[];
  settings: SpeechSettings;
  active: string | null;
  error: { owner: string; message: string } | null;
};

/** One active utterance per authenticated shell. Its owner is the clicked button,
 * not the text: two equal strings in different cards have independent lifecycles. */
export class SpeechManager {
  private state: SpeechState;
  private listeners = new Set<() => void>();
  private generation = 0;
  constructor(private provider: SpeechProvider | null, private storage?: StorageLike) {
    this.state = { supported: !!provider, voices: [], settings: loadSettings(storage), active: null, error: null };
  }
  getSnapshot = (): SpeechState => this.state;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };
  private update(patch: Partial<SpeechState>) {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach(listener => listener());
  }
  refresh = () => {
    let voices: Voice[] = [];
    try { voices = this.provider?.voices() ?? []; } catch { /* unavailable */ }
    if (JSON.stringify(voices) !== JSON.stringify(this.state.voices)) {
      this.update({ voices });
    }
  };
  connect = () => {
    const unsubscribe = this.provider?.onVoicesChanged(this.refresh);
    this.refresh();
    return () => { unsubscribe?.(); this.stop(); };
  };
  stop = (owner?: string) => {
    const active = this.state.active;
    if (owner !== undefined && owner !== active && owner !== this.state.error?.owner) return;
    if (active !== null && (owner === undefined || owner === active)) {
      // Invalidate before cancel(), which may synchronously emit an error/end.
      this.generation++;
      this.update({ active: null, error: null });
      try { this.provider?.stop(); } catch { /* cancellation is best effort */ }
    } else if (this.state.error && (owner === undefined || owner === this.state.error.owner)) {
      this.update({ error: null });
    }
  };
  toggle = (owner: string, lang: Lang, text: string) => {
    if (this.state.active === owner) { this.stop(owner); return; }
    this.stop();
    const fail = (message: string) => this.update({ active: null, error: { owner, message } });
    if (!this.provider) { fail("Этот браузер не поддерживает озвучивание."); return; }
    const input = text.trim();
    if (!input || Array.from(input).length > MAX_SPEECH_LENGTH) {
      fail(`Выберите непустой фрагмент до ${MAX_SPEECH_LENGTH} символов.`); return;
    }
    // Voices may appear asynchronously after document load.
    this.refresh();
    const voice = chooseVoice(this.state.voices, lang, this.state.settings.voiceIds[lang]);
    if (!voice) { fail("Нет локального голоса для этого языка. Проверьте настройки озвучивания."); return; }
    const generation = ++this.generation;
    this.update({ active: owner, error: null });
    const stillCurrent = () => generation === this.generation && this.state.active === owner;
    try {
      // Called synchronously by the user gesture, never by an effect or autoplay.
      this.provider.speak(input, voice, this.state.settings.rate, {
        end: () => { if (stillCurrent()) this.update({ active: null }); },
        error: () => { if (stillCurrent()) fail("Не удалось воспроизвести речь. Проверьте голос и попробуйте снова."); },
      });
    } catch { if (stillCurrent()) fail("Не удалось начать озвучивание. Проверьте голос и попробуйте снова."); }
  };
  private save(settings: SpeechSettings) {
    this.stop();
    this.update({ settings });
    try { this.storage?.setItem(STORAGE_KEY, JSON.stringify(settings)); } catch { /* keep in session */ }
  }
  setRate = (rate: number) => {
    if (validRate(rate) && rate !== this.state.settings.rate) this.save({ ...this.state.settings, rate });
  };
  setVoice = (lang: Lang, id: string) => {
    if (id && !voicesFor(this.state.voices, lang).some(v => v.id === id)) return;
    const voiceIds = { ...this.state.settings.voiceIds };
    if (id) voiceIds[lang] = id;
    else delete voiceIds[lang];
    this.save({ ...this.state.settings, voiceIds });
  };
}
