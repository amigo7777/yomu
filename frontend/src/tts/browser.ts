import type { SpeechProvider, Voice } from "./speech";

const nativeId = (voice: SpeechSynthesisVoice) => JSON.stringify([voice.voiceURI, voice.lang]);

/** The browser's voice list can include cloud voices. Never expose or use them,
 * and never call speak without an explicit, still-available local native voice. */
export function createBrowserProvider(win: Window & typeof globalThis): SpeechProvider | null {
  try {
    const synth = win.speechSynthesis;
    const Utterance = win.SpeechSynthesisUtterance;
    if (!synth || typeof Utterance !== "function" || typeof synth.getVoices !== "function" ||
        typeof synth.speak !== "function" || typeof synth.cancel !== "function") return null;
    const localVoices = () => synth.getVoices().filter(v => v.localService === true);
    // Retain a strong reference until completion/cancellation.
    let current: SpeechSynthesisUtterance | null = null;
    return {
      voices: () => [...new Map(localVoices().map(v => [nativeId(v), {
        id: nativeId(v), name: v.name, lang: v.lang, isDefault: v.default,
      } satisfies Voice])).values()],
      onVoicesChanged(listener) {
        if (typeof synth.addEventListener !== "function" || typeof synth.removeEventListener !== "function") return () => {};
        synth.addEventListener("voiceschanged", listener);
        return () => synth.removeEventListener("voiceschanged", listener);
      },
      speak(text, voice, rate, callbacks) {
        const native = localVoices().find(v => nativeId(v) === voice.id && v.lang === voice.lang);
        if (!native) throw new Error("Local voice no longer available");
        const utterance = new Utterance(text);
        utterance.voice = native;
        utterance.lang = native.lang;
        utterance.rate = rate;
        const finish = (callback: () => void) => {
          if (current === utterance) current = null;
          callback();
        };
        utterance.onend = () => finish(callbacks.end);
        utterance.onerror = () => finish(callbacks.error);
        current = utterance;
        try { synth.speak(utterance); }
        catch (e) { current = null; throw e; }
      },
      stop() { current = null; synth.cancel(); },
    };
  } catch { return null; }
}
