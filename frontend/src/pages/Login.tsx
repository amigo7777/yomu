import { FormEvent, useState } from "react";
import { Navigate } from "react-router-dom";
import { errMsg } from "../api";
import { useAuth } from "../auth";

export default function Login() {
  const { email: current, signIn } = useAuth();
  const [register, setRegister] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (current) return <Navigate to="/" replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await signIn(email, password, register);
    } catch (err) {
      setError(errMsg(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth">
      <h1 className="auth-title" lang="ja">
        読む
      </h1>
      <p className="auth-sub">Читайте книги на японском и корейском: нажмите на слово или предложение, чтобы увидеть перевод и разбор.</p>
      <form onSubmit={submit} className="stack">
        <label>
          Email
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" />
        </label>
        <label>
          Пароль {register && <span className="muted">(не короче 8 символов)</span>}
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={8}
            autoComplete={register ? "new-password" : "current-password"}
          />
        </label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="btn primary" disabled={busy}>
          {register ? "Создать аккаунт" : "Войти"}
        </button>
      </form>
      <button className="linklike" onClick={() => { setRegister(!register); setError(""); }}>
        {register ? "У меня уже есть аккаунт" : "Создать аккаунт"}
      </button>
    </main>
  );
}
