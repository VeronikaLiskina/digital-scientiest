import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { usersApi } from "../api/usersApi";
import type { Account } from "../api/profileApi";
import { PageHeader } from "../components/common/PageHeader";
import { UserEditor } from "../components/users/UserEditor";

export function UserEditPage() {
  const { userId } = useParams();
  const navigate = useNavigate();
  const [account, setAccount] = useState<Account | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    window.scrollTo(0, 0);
    setAccount(null); setError(""); setLoading(true);
    const id = Number(userId);
    if (!Number.isSafeInteger(id) || id <= 0) {
      setError("Пользователь не найден."); setLoading(false);
      return;
    }
    usersApi.getAll().then(users => {
      if (!active) return;
      const selected = users.find(user => user.id === id);
      if (selected) setAccount(selected);
      else setError("Пользователь не найден.");
    }).catch(reason => {
      if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить пользователя.");
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [userId, attempt]);

  return <section className="users-page user-edit-page">
    <PageHeader title="Редактирование пользователя" description="Роль, доступ к системе и связь с автором."
      actions={<Link className="button button_secondary" to="/admin/users">К списку пользователей</Link>} />
    {loading && <p role="status">Загрузка…</p>}
    {error && <section className="card users-page__editor">
      <p className="error" role="alert">{error}</p>
      <button className="button button_secondary" type="button" onClick={() => setAttempt(current => current + 1)}>Повторить загрузку</button>
    </section>}
    {account && <UserEditor key={account.id} account={account}
      onClose={() => { window.scrollTo(0, 0); navigate("/admin/users"); }}
      onSaved={async saved => {
        window.scrollTo(0, 0);
        await navigate("/admin/users", { state: { savedUsername: saved.username } });
      }} />}
  </section>;
}
