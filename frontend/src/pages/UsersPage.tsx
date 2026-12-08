import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link, useLocation } from "react-router-dom";

import type { AuthUser } from "../api/authApi";
import { usersApi } from "../api/usersApi";
import type { ClaimQueueItem } from "../api/usersApi";
import { authorshipLabels } from "../api/profileApi";
import type { Account } from "../api/profileApi";
import type { Author } from "../types/entities";
import { AuthorPicker } from "../components/common/AuthorPicker";
import { ClaimReviewCard } from "../components/users/ClaimReviewCard";
import { PageHeader } from "../components/common/PageHeader";

export function UsersPage() {
  const location = useLocation();
  const savedUsername = typeof location.state?.savedUsername === "string" ? location.state.savedUsername : null;
  const [users, setUsers] = useState<Account[]>([]);
  const [role, setRole] = useState<AuthUser["role"]>("researcher");
  const [isAuthor, setIsAuthor] = useState(false);
  const [author, setAuthor] = useState<Author | null>(null);
  const [claims, setClaims] = useState<ClaimQueueItem[]>([]);
  const [claimsError, setClaimsError] = useState("");
  const [username, setUsername] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [listError, setListError] = useState("");
  const [message, setMessage] = useState(savedUsername ? `Изменения учётной записи «${savedUsername}» сохранены.` : "");

  async function refresh() {
    const [accounts, queue] = await Promise.all([usersApi.getAll(), usersApi.claims()]);
    setUsers(accounts); setClaims(queue); setClaimsError(""); setListError("");
  }

  useEffect(() => {
    let active = true;
    usersApi.getAll().then(data => { if (active) setUsers(data); })
      .catch(() => { if (active) setListError(savedUsername
        ? "Изменения сохранены, но не удалось загрузить список. Нажмите «Обновить список»."
        : "Не удалось загрузить список пользователей. Обновите страницу."); })
      .finally(() => { if (active) setLoading(false); });
    usersApi.claims().then(data => { if (active) setClaims(data); })
      .catch(() => { if (active) setClaimsError("Не удалось загрузить заявки."); });
    return () => { active = false; };
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || loading) return;
    setError(""); setMessage("");
    if (!username.trim() || /\s/.test(username.trim())) {
      setError("Укажите логин без пробелов."); return;
    }
    if (password.length < 12 || !password.trim()) {
      setError("Пароль должен содержать не менее 12 символов."); return;
    }
    if (password !== confirmation) {
      setError("Пароли не совпадают."); return;
    }
    setBusy(true);
    try {
      const created = await usersApi.create({ username: username.trim(), full_name: fullName.trim() || null, password,
        role, is_author: isAuthor, author_id: isAuthor ? author?.id ?? null : null });
      setUsers(current => [created, ...current.filter(user => user.id !== created.id)]);
      setUsername(""); setFullName(""); setPassword(""); setConfirmation("");
      setRole("researcher"); setIsAuthor(false); setAuthor(null);
      setMessage(`Учётная запись «${created.username}» создана. Передайте сотруднику логин и заданный пароль. Вход — на странице /login.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось создать учётную запись.");
    } finally { setBusy(false); }
  }

  return <section className="dictionary-page users-page">
    <PageHeader title="Пользователи" description="Учётные записи, роли и подтверждение авторства."
      actions={<Link className="button button_secondary" to="/admin">В админку</Link>} />
    <div className="dictionary-page__content">
      <section className="card dictionary-page__form-card">
        <h2>Новая учётная запись</h2>
        <p>Роль определяет права доступа. Связь с автором указывается отдельно.</p>
        <form className="form" onSubmit={submit}>
          <label>Логин<input name="username" autoComplete="off" required maxLength={255} value={username} disabled={busy}
            onChange={event => setUsername(event.target.value)} placeholder="ivan.petrov" />
            <small>Без пробелов. Сотрудник будет использовать его для входа.</small></label>
          <label>Имя и фамилия<input name="full_name" autoComplete="off" maxLength={255} value={fullName} disabled={busy}
            onChange={event => setFullName(event.target.value)} placeholder="Иван Петров — необязательно" /></label>
          <label>Роль<select name="role" required value={role} disabled={busy} onChange={event => setRole(event.target.value as AuthUser["role"])}>
            <option value="researcher">Научный сотрудник</option><option value="curator">Администратор</option>
          </select></label>
          <label>Является автором научных публикаций<select name="is_author" value={isAuthor ? "yes" : "no"} disabled={busy}
            onChange={event => { setIsAuthor(event.target.value === "yes"); setAuthor(null); }}>
            <option value="no">Нет</option><option value="yes">Да</option>
          </select></label>
          {isAuthor && <AuthorPicker value={author} onChange={setAuthor} disabled={busy} />}
          <label>Пароль<input name="password" type="password" autoComplete="new-password" required minLength={12} maxLength={1024}
            value={password} disabled={busy} onChange={event => setPassword(event.target.value)} />
            <small>Не менее 12 символов. Сохраните пароль перед созданием учётки.</small></label>
          <label>Повторите пароль<input name="password_confirmation" type="password" autoComplete="new-password" required minLength={12} maxLength={1024}
            value={confirmation} disabled={busy} onChange={event => setConfirmation(event.target.value)} /></label>
          {error && <p className="error" role="alert">{error}</p>}
          <button className="button" disabled={busy || loading} type="submit">{busy ? "Создаём…" : "Создать учётную запись"}</button>
        </form>
        {message && <p className="users-page__success" role="status">{message}</p>}
      </section>
      <section className="card users-page__list" aria-label="Список пользователей">
        <h2>Учётные записи</h2>
        {loading && <p role="status">Загрузка…</p>}
        {listError && <p className="error" role="alert">{listError}</p>}
        {!loading && !listError && users.length === 0 && <p>Учётных записей пока нет.</p>}
        {users.length > 0 && <div className="table-wrapper"><table>
          <thead><tr><th>Сотрудник</th><th>Логин</th><th>Роль</th><th>Учётная запись</th><th>Авторство</th><th>Автор</th><th>Действия</th></tr></thead>
          <tbody>{users.map(user => <tr key={user.id}>
            <td>{user.full_name || "—"}</td><td>{user.username}</td>
            <td>{user.role === "curator" ? "Администратор" : "Научный сотрудник"}</td>
            <td>{user.is_active ? "Активна" : "Отключена"}</td>
            <td>{authorshipLabels[user.authorship_status]}</td><td>{user.author?.full_name || "—"}</td>
            <td><Link className="button button_secondary" to={`/admin/users/${user.id}/edit`}>Изменить</Link></td>
          </tr>)}</tbody>
        </table></div>}
      </section>
    </div>
    <section className="card users-page__claims" aria-label="Заявки на авторство">
      <h2>Заявки на авторство</h2>
      {claimsError && <p className="error" role="alert">{claimsError}</p>}
      <button className="button button_secondary" type="button" onClick={() => refresh().catch(() => setClaimsError("Не удалось обновить данные."))}>Обновить список</button>
      {!claimsError && !claims.length && <p>Ожидающих заявок нет.</p>}
      {claims.map(claim => <ClaimReviewCard key={claim.id} claim={claim} onReviewed={async id => {
        setClaims(current => current.filter(item => item.id !== id));
        try { await refresh(); }
        catch { setClaimsError("Заявка рассмотрена, но не удалось обновить учётные записи. Нажмите «Обновить список»."); }
      }} />)}
    </section>
  </section>;
}
