import { useState } from "react";
import type { FormEvent } from "react";
import { usersApi } from "../../api/usersApi";
import type { UserUpdate } from "../../api/usersApi";
import type { Account } from "../../api/profileApi";
import { useAuth } from "../../context/AuthContext";
import { AuthorPicker } from "../common/AuthorPicker";

interface Props {
  account: Account;
  onSaved: (account: Account) => Promise<void>;
  onClose: () => void;
}
export function UserEditor({ account, onSaved, onClose }: Props) {
  const { user } = useAuth();
  const [role, setRole] = useState(account.role);
  const [active, setActive] = useState(account.is_active);
  const [intent, setIntent] = useState(account.is_author);
  const [author, setAuthor] = useState(account.author);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function save(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const target = intent ? author?.id ?? null : null;
    if ((account.author && target !== account.author.id) || (!intent && account.authorship_status === "pending")) {
      if (!window.confirm("Изменить связь с автором? Ожидающая заявка будет отменена. Публикации и PDF сохранятся.")) return;
    }
    const changes: UserUpdate = {};
    if (role !== account.role) changes.role = role;
    if (active !== account.is_active) changes.is_active = active;
    if (intent !== account.is_author) changes.is_author = intent;
    if (target !== (account.author?.id ?? null)) changes.author_id = target;
    setBusy(true); setError("");
    try { const saved = await usersApi.update(account.id, changes); await onSaved(saved); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось сохранить изменения"); }
    finally { setBusy(false); }
  }
  return <section className="card users-page__editor" aria-label="Редактирование пользователя">
    <h2>Учётная запись: {account.full_name || account.username}</h2>
    <form className="form" onSubmit={save}>
      <label>Роль<select name="edit_role" value={role} disabled={busy || user?.id === account.id}
        onChange={event => setRole(event.target.value as Account["role"])}>
        <option value="researcher">Научный сотрудник</option><option value="curator">Администратор</option>
      </select></label>
      <label>Учётная запись<select name="edit_active" value={active ? "yes" : "no"} disabled={busy || user?.id === account.id}
        onChange={event => setActive(event.target.value === "yes")}>
        <option value="yes">Активна</option><option value="no">Отключена</option>
      </select></label>
      <p className="muted">При отключении вход блокируется, связь с автором сохраняется до явной отвязки.</p>
      <label>Является автором научных публикаций<select name="edit_is_author" value={intent ? "yes" : "no"} disabled={busy}
        onChange={event => { setIntent(event.target.value === "yes"); if (event.target.value === "no") setAuthor(null); }}>
        <option value="no">Нет</option><option value="yes">Да</option>
      </select></label>
      {intent && <AuthorPicker value={author} onChange={setAuthor} disabled={busy} />}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="form-actions"><button className="button" type="submit" disabled={busy}>Сохранить изменения</button>
        <button className="button button_secondary" type="button" disabled={busy} onClick={onClose}>Отмена</button></div>
    </form>
  </section>;
}
