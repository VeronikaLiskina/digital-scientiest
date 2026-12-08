import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { profileApi } from "../api/profileApi";
import type { Account } from "../api/profileApi";
import { PublicationCard } from "../components/common/PublicationCard";
import { PageHeader } from "../components/common/PageHeader";
import { ListTitle } from "../components/common/ListTitle";
import type { Publication } from "../types/entities";

export function MyPublicationsPage() {
  const [profile, setProfile] = useState<Account | null>(null);
  const [items, setItems] = useState<Publication[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const account = await profileApi.get();
        if (!active) return;
        setProfile(account);
        if (account.author) {
          const publications = await profileApi.publications();
          if (active) setItems(publications);
        }
      } catch (reason) { if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить публикации"); }
      finally { if (active) setLoading(false); }
    })();
    return () => { active = false; };
  }, []);
  return <section className="reader-publications-page">
    <PageHeader title="Мои публикации" description={profile?.author ? `Автор: ${profile.author.full_name}` : "Публикации, связанные с подтверждённым автором."}
      actions={<Link className="button button_secondary" to="/profile">Мой профиль</Link>} />
    {error && <p className="error" role="alert">{error}</p>}
    {loading && <p role="status">Загрузка…</p>}
    {!loading && !error && (profile?.author ? <section className="card">
      <ListTitle count={items.length} />
      <div className="reader-publication-list">
        {items.map(publication => <PublicationCard key={publication.id} publication={publication} />)}
        {!items.length && <p className="empty">У этого автора пока нет публикаций в базе.</p>}
      </div>
    </section> : <section className="card profile-page__card"><p>Чтобы увидеть свои публикации, подтвердите связь с автором в профиле.</p><Link to="/profile">Перейти в профиль</Link></section>)}
  </section>;
}
