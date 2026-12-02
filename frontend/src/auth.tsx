import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { api, hasToken, setToken, setUnauthorizedHandler } from "./api";

type AuthState = {
  email: string | null;
  loading: boolean;
  signIn: (email: string, password: string, register: boolean) => Promise<void>;
  signOut: () => void;
};

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [email, setEmail] = useState<string | null>(null);
  const [loading, setLoading] = useState(hasToken());

  const signOut = useCallback(() => {
    setToken(null);
    setEmail(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(signOut);
    if (!hasToken()) return;
    api
      .me()
      .then((u) => setEmail(u.email))
      .catch(() => setToken(null))
      .finally(() => setLoading(false));
  }, [signOut]);

  const signIn = useCallback(async (mail: string, password: string, register: boolean) => {
    const { token } = await (register ? api.register(mail, password) : api.login(mail, password));
    setToken(token);
    setEmail((await api.me()).email);
  }, []);

  return <Ctx.Provider value={{ email, loading, signIn, signOut }}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth вне AuthProvider");
  return v;
}
