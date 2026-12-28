import { Link, Navigate, Outlet, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import Library from "./pages/Library";
import Login from "./pages/Login";
import Reader from "./pages/Reader";
import Vocab from "./pages/Vocab";
import Study from "./pages/Study";

function Shell() {
  const { email, loading, signOut } = useAuth();
  if (loading) return <p className="center-note">Загрузка…</p>;
  if (!email) return <Navigate to="/login" replace />;
  return (
    <>
      <header className="topbar">
        <Link to="/" className="brand" aria-label="Yomu — на главную">
          <span lang="ja">読む</span> Yomu
        </Link>
        <nav>
          <Link to="/">Библиотека</Link>
          <Link to="/vocab">Мой словарь</Link>
          <Link to="/study">Повторение</Link>
          <button className="linklike" onClick={signOut} title={email}>
            Выйти
          </button>
        </nav>
      </header>
      <Outlet />
    </>
  );
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<Shell />}>
        <Route path="/" element={<Library />} />
        <Route path="/books/:id" element={<Reader />} />
        <Route path="/vocab" element={<Vocab />} />
        <Route path="/study" element={<Study />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
