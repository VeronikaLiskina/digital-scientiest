import { useEffect, useId, useState } from "react";
import { authorsApi } from "../../api/authorsApi";
import type { Author } from "../../types/entities";

interface Props {
  value: Author | null;
  onChange: (author: Author | null) => void;
  disabled?: boolean;
}

export function AuthorPicker({ value, onChange, disabled }: Props) {
  const [query, setQuery] = useState("");
  const [authors, setAuthors] = useState<Author[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const id = useId();
  useEffect(() => {
    let active = true;
    setLoading(true);
    const timer = setTimeout(() => {
      authorsApi.search(query).then(items => { if (active) { setAuthors(items); setError(""); } })
        .catch(() => { if (active) { setAuthors([]); setError("Не удалось загрузить авторов. Измените запрос, чтобы повторить поиск."); } })
        .finally(() => { if (active) setLoading(false); });
    }, 250);
    return () => { active = false; clearTimeout(timer); };
  }, [query]);
  const options = value && !authors.some(item => item.id === value.id) ? [value, ...authors] : authors;
  return <div className="author-picker">
    <label htmlFor={`${id}-search`}>Поиск автора по ФИО</label>
    <input id={`${id}-search`} type="search" value={query} disabled={disabled}
      onChange={event => setQuery(event.target.value)} placeholder="Начните вводить фамилию" />
    <label htmlFor={`${id}-author`}>Автор из справочника</label>
    <select id={`${id}-author`} value={value?.id ?? ""} disabled={disabled || loading || !!error}
      onChange={event => onChange(options.find(item => item.id === Number(event.target.value)) ?? null)}>
      <option value="">Не привязан</option>
      {options.map(author => <option key={author.id} value={author.id}>{author.full_name}{author.organization ? ` — ${author.organization}` : ""}</option>)}
    </select>
    {loading && <small role="status">Поиск…</small>}
    {error && <small className="error" role="alert">{error}</small>}
    {!loading && !error && !authors.length && <small>Автор не найден. Обратитесь к администратору, чтобы добавить его в справочник.</small>}
    <small>Выберите существующую запись. Если её нет, можно сохранить авторство без привязки.</small>
  </div>;
}
