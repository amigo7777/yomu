import { createContext, useContext, useEffect, useId, useLayoutEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import type { Lang } from "../api";
import { createBrowserProvider } from "./browser";
import { SpeechManager } from "./speech";

const Context = createContext<SpeechManager | null>(null);

export function SpeechProvider({ children }: { children: ReactNode }) {
  const [manager] = useState(() => {
    let storage: Storage | undefined;
    try { storage = window.localStorage; } catch { /* blocked storage */ }
    return new SpeechManager(createBrowserProvider(window), storage);
  });
  useEffect(() => manager.connect(), [manager]);
  return <Context.Provider value={manager}>{children}</Context.Provider>;
}

export function useSpeechManager() {
  const manager = useContext(Context);
  if (!manager) throw new Error("SpeechProvider is missing");
  return manager;
}

export function useSpeech() {
  const manager = useSpeechManager();
  return { manager, state: useSyncExternalStore(manager.subscribe, manager.getSnapshot) };
}

export function SpeechButton({ lang, text, label, scope = "", disabled = false, compact = false }: {
  lang: Lang; text: string; label: string; scope?: string; disabled?: boolean; compact?: boolean;
}) {
  const { manager, state } = useSpeech();
  const owner = useId();
  // Stop when the displayed occurrence changes or disappears, even if a new
  // occurrence has identical text. A late cleanup must not stop a different owner.
  useLayoutEffect(() => () => manager.stop(owner), [manager, owner, text, lang, scope, disabled]);
  const active = state.active === owner;
  const error = state.error?.owner === owner ? state.error.message : null;
  const action = active ? "Остановить озвучивание" : label;
  return <div className="tts-control">
    <button type="button" className={"btn ghost small tts-button" + (active ? " tts-active" : "")}
      disabled={disabled} aria-label={action} aria-pressed={active} title={action}
      aria-describedby={error ? owner + "-error" : undefined}
      onClick={() => manager.toggle(owner, lang, text)}>
      <span aria-hidden="true">{active ? "■" : "🔊"}</span>
      {!compact && <span>{active ? "Остановить" : label}</span>}
    </button>
    {error && <span id={owner + "-error"} className="error small tts-error" role="status">{error}</span>}
  </div>;
}
