import { useState } from "react";
import { useEffect } from "react";
import type { FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { authApi } from "../api/authApi";
import type { LoginAccount } from "../api/authApi";
import { useAuth } from "../context/AuthContext";
import { BookIcon } from "../components/icons/AppIcons";

function ArrowRight() {
  return <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M4 12h15m-6-6 6 6-6 6" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" /></svg>;
}

export function LoginPage() {
  const { user, loading, localLogin, login } = useAuth();
  const location = useLocation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [localName, setLocalName] = useState<string | null>(null);
  const [accounts, setAccounts] = useState<LoginAccount[]>([]);
  const [selectedAccount, setSelectedAccount] = useState("");
  const [optionsLoading, setOptionsLoading] = useState(true);
  useEffect(() => {
    let active = true;
    setOptionsLoading(true);
    authApi.options().then((options) => {
      if (active) {
        const available = options.local_login_available ? options.accounts ?? [] : [];
        setAccounts(available);
        setSelectedAccount(available.length === 1 ? String(available[0].id) : "");
        setLocalName(options.local_login_available ? options.display_name || null : null);
      }
    }).catch(() => {
      if (active) setLocalName(null);
    }).finally(() => {
      if (active) setOptionsLoading(false);
    });
    return () => { active = false; };
  }, []);
  const requested = (location.state as { from?: unknown } | null)?.from;
  const destination = typeof requested === "string" && requested.startsWith("/") && !requested.startsWith("//") && requested !== "/login" ? requested : "/";

  async function submitLocal() {
    setError("");
    setBusy(true);
    try { await localLogin(accounts.length ? Number(selectedAccount) : undefined); }
    catch { setError("Не удалось выполнить вход. Проверьте соединение и попробуйте снова."); }
    finally { setBusy(false); }
  }

  async function submitPassword(event: FormEvent) {
    event.preventDefault();
    setError(""); setBusy(true);
    try { await login(username.trim(), password); }
    catch { setError("Не удалось войти. Проверьте логин, пароль и соединение. Если было много попыток, подождите немного."); }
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
          <p className="auth-card__description">{accounts.length ? "Выберите свою учётную запись и войдите без пароля." : "Войдите в свой профиль, чтобы перейти к работе."}</p>
          {optionsLoading && <p role="status">Загружаем профиль…</p>}
          {!optionsLoading && accounts.length > 0 && <form className="form" onSubmit={event => { event.preventDefault(); void submitLocal(); }}>
            <label htmlFor="login-account">Ваша учётная запись</label>
            <select id="login-account" name="account" value={selectedAccount} required disabled={busy}
              onChange={event => setSelectedAccount(event.target.value)}>
              <option value="" disabled>Выберите профиль</option>
              {accounts.map(account => <option key={account.id} value={account.id}>
                {account.full_name || account.username}{account.full_name ? ` (${account.username})` : ""} · {account.role === "curator" ? "Администратор" : "Научный сотрудник"}
              </option>)}
            </select>
            <button className="button auth-enter" type="submit" disabled={busy || !selectedAccount}>
              <span>{busy ? "Входим…" : "Войти без пароля"}</span><ArrowRight />
            </button>
          </form>}
          {!optionsLoading && !accounts.length && localName && <>
            <div className="auth-profile">
              <span className="auth-profile__avatar">{localName.split(/\s+/).slice(0, 2).map(part => part[0]).join("")}</span>
              <div className="auth-profile__info"><span className="auth-profile__label">Ваш профиль</span><strong>{localName}</strong></div>
            </div>
            <button className="button auth-enter" type="button" aria-label={`Войти как ${localName}`} disabled={busy} onClick={submitLocal}><span>{busy ? "Входим…" : "Войти"}</span><ArrowRight /></button>
            <p className="auth-card__hint">Быстрый вход в локальный профиль.</p>
          </>}
          {!optionsLoading && !accounts.length && !localName && <>
            <p className="auth-card__hint">Войдите по логину и паролю, полученным у администратора.</p>
          </>}
          <details className="auth-password" open={!localName && !accounts.length}>
            <summary>Вход по логину и паролю <span className="auth-password__chevron" aria-hidden="true">⌄</span></summary>
            <form className="form" onSubmit={submitPassword}>
              <label>Логин<input name="username" autoComplete="username" required maxLength={255} value={username}
                disabled={busy} onChange={event => setUsername(event.target.value)} /></label>
              <label>Пароль<input name="password" type="password" autoComplete="current-password" required maxLength={1024}
                value={password} disabled={busy} onChange={event => setPassword(event.target.value)} /></label>
              <button className="button auth-enter" type="submit" disabled={busy}>{busy ? "Входим…" : "Войти по паролю"}</button>
            </form>
          </details>
          {error && <p className="auth-card__error" role="alert">{error}</p>}
        </div>
      </section>
    </main>
  );
}
