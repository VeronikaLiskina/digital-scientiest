import { useState } from "react";
import { useEffect } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { authApi } from "../api/authApi";
import { useAuth } from "../context/AuthContext";
import { BookIcon } from "../components/icons/AppIcons";

function ArrowRight() {
  return <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M4 12h15m-6-6 6 6-6 6" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" /></svg>;
}

export function LoginPage() {
  const { user, loading, localLogin } = useAuth();
  const location = useLocation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [localName, setLocalName] = useState<string | null>(null);
  const [optionsLoading, setOptionsLoading] = useState(true);
  const [optionsAttempt, setOptionsAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setOptionsLoading(true);
    authApi.options().then((options) => {
      if (active) setLocalName(options.local_login_available ? options.display_name || "Ваш профиль" : null);
    }).catch(() => {
      if (active) setLocalName(null);
    }).finally(() => {
      if (active) setOptionsLoading(false);
    });
    return () => { active = false; };
  }, [optionsAttempt]);
  const requested = (location.state as { from?: unknown } | null)?.from;
  const destination = typeof requested === "string" && requested.startsWith("/") && !requested.startsWith("//") && requested !== "/login" ? requested : "/";

  async function submitLocal() {
    setError("");
    setBusy(true);
    try { await localLogin(); }
    catch { setError("Не удалось выполнить вход. Проверьте соединение и попробуйте снова."); }
    finally { setBusy(false); }
  }

  if (loading) return <main className="auth-status" role="status"><span className="auth-status__logo"><BookIcon /></span><p>Открываем рабочее пространство…</p></main>;
  if (user) return <Navigate to={destination} replace />;
  return (
    <main className="auth-page">
      <header className="auth-header">
        <div className="auth-header__inner">
          <div className="auth-brand">
            <span className="auth-brand__icon"><BookIcon /></span>
            <span className="auth-brand__name">Цифровой учёный</span>
          </div>
          <span className="auth-header__institute">Институт земной коры СО РАН</span>
        </div>
      </header>
      <section className="auth-workspace" aria-labelledby="login-title">
        <div className="auth-card">
          <h1 id="login-title">Вход в систему</h1>
          <p className="auth-card__description">Войдите в свой профиль, чтобы перейти к работе.</p>
          {optionsLoading && <p role="status">Загружаем профиль…</p>}
          {!optionsLoading && localName && <>
            <div className="auth-profile">
              <span className="auth-profile__avatar">{localName.split(/\s+/).slice(0, 2).map(part => part[0]).join("")}</span>
              <div className="auth-profile__info"><span className="auth-profile__label">Ваш профиль</span><strong>{localName}</strong></div>
            </div>
            <button className="button auth-enter" type="button" aria-label={`Войти как ${localName}`} disabled={busy} onClick={submitLocal}><span>{busy ? "Входим…" : "Войти"}</span><ArrowRight /></button>
            <p className="auth-card__hint">Сейчас пароль для входа не нужен.</p>
          </>}
          {!optionsLoading && !localName && <>
            <p className="auth-card__error" role="alert">Вход временно недоступен. Проверьте соединение и попробуйте ещё раз.</p>
            <button className="button auth-enter" type="button" onClick={() => setOptionsAttempt(attempt => attempt + 1)}>Повторить</button>
          </>}
          {error && <p className="auth-card__error" role="alert">{error}</p>}
        </div>
      </section>
    </main>
  );
}
