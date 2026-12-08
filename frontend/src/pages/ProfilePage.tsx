import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";
import { authorshipLabels, profileApi } from "../api/profileApi";
import type { Account } from "../api/profileApi";
import { AuthorPicker } from "../components/common/AuthorPicker";
import { PageHeader } from "../components/common/PageHeader";
import type { Author } from "../types/entities";

export function ProfilePage() {
  const [profile, setProfile] = useState<Account | null>(null);
  const [intent, setIntent] = useState(false);
  const [selected, setSelected] = useState<Author | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let active = true;
    profileApi.get().then(data => { if (active) { setProfile(data); setIntent(data.is_author); } })
      .catch(reason => { if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить профиль"); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  async function saveIntent(event: FormEvent) {
    event.preventDefault();
    if (!profile || busy) return;
    const losesLink = !intent && (profile.author !== null || profile.authorship_status === "pending");
    if (losesLink && !window.confirm("Отвязать автора и отменить ожидающую заявку? Публикации и PDF сохранятся.")) return;
    setBusy(true); setError(""); setMessage("");
    try {
      setProfile(await profileApi.setAuthorship(intent, losesLink));
      setSelected(null); setMessage("Авторство сохранено.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось сохранить авторство"); }
    finally { setBusy(false); }
  }

  async function submitClaim(event: FormEvent) {
    event.preventDefault();
    if (!selected || busy) return;
    setBusy(true); setError(""); setMessage("");
    try {
      await profileApi.claim(selected.id);
      const current = await profileApi.get();
      setProfile(current); setIntent(current.is_author); setSelected(null);
      setMessage("Заявка отправлена администратору.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось отправить заявку"); }
    finally { setBusy(false); }
  }

  return <section className="profile-page">
    <PageHeader title="Мой профиль" description="Учётная запись и связь с автором научных публикаций."
      actions={<Link className="button button_secondary" to="/">На главную</Link>} />
    {loading && <p role="status">Загрузка…</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {message && <p className="users-page__success" role="status">{message}</p>}
    {profile && <div className="profile-page__grid">
      <section className="card profile-page__card">
        <h2>{profile.full_name || profile.username}</h2>
        <dl><dt>Логин</dt><dd>{profile.username}</dd>
          <dt>Роль</dt><dd>{profile.role === "curator" ? "Администратор" : "Научный сотрудник"}</dd>
          <dt>Статус авторства</dt><dd>{authorshipLabels[profile.authorship_status]}</dd>
          <dt>Привязанный автор</dt><dd>{profile.author?.full_name || "Не привязан"}</dd>
        </dl>
        {profile.author && <Link className="button" to="/my-publications">Мои публикации</Link>}
        <p className="muted">Роль меняет администратор. Авторство не изменяет права доступа.</p>
      </section>
      <section className="card profile-page__card">
        <h2>Авторство</h2>
        <form className="form" onSubmit={saveIntent}>
          <label>Является автором научных публикаций
            <select value={intent ? "yes" : "no"} disabled={busy} onChange={event => setIntent(event.target.value === "yes")}>
              <option value="no">Нет</option><option value="yes">Да</option>
            </select>
          </label>
          <button className="button button_secondary" type="submit" disabled={busy || intent === profile.is_author}>Сохранить авторство</button>
        </form>
        {profile.authorship_status === "pending" && <p role="status">Заявка на автора «{profile.claim?.author_name}» ожидает подтверждения администратора. Для отмены выберите «Нет» и сохраните авторство.</p>}
        {profile.authorship_status === "rejected" && <p className="error">Причина отклонения: {profile.claim?.reason}. Вы можете подать заявку повторно.</p>}
        {intent && !profile.author && profile.authorship_status !== "pending" && <form className="form profile-page__claim" onSubmit={submitClaim}>
          <AuthorPicker value={selected} onChange={setSelected} disabled={busy} />
          <p>Если вашей записи нет в справочнике, обратитесь к администратору. Можно остаться автором без привязки.</p>
          <button className="button" type="submit" disabled={busy || !selected}>Отправить заявку</button>
        </form>}
        {profile.author && <button className="button button_secondary profile-page__claim" disabled={busy} type="button" onClick={async () => {
          if (!window.confirm("Отвязать автора? Публикации и PDF сохранятся. Позже можно подать новую заявку.")) return;
          setBusy(true); setError(""); setMessage("");
          try { const data = await profileApi.setAuthorship(false, true); setProfile(data); setIntent(false); setMessage("Автор отвязан."); }
          catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось отвязать автора"); }
          finally { setBusy(false); }
        }}>Отвязать автора</button>}
      </section>
    </div>}
  </section>;
}
