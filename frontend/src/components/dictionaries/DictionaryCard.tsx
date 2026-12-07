interface DictionaryCardProps {
  title: string;
  subtitle?: string | null;
  onEdit?: () => void;
  onDelete?: () => void;
  disabled?: boolean;
}

export function DictionaryCard({ title, subtitle, onEdit, onDelete, disabled = false }: DictionaryCardProps) {
  return (
    <article className="dictionary-card">
      <div className="dictionary-card__content">
        <h3>{title}</h3>
        {subtitle && <p>{subtitle}</p>}
      </div>

      {(onEdit || onDelete) && (
        <div className="dictionary-card__actions">
          {onEdit && (
            <button className="button button_secondary" type="button" onClick={onEdit} disabled={disabled}>
              Редактировать
            </button>
          )}
          {onDelete && (
            <button className="button button_danger" type="button" onClick={onDelete} disabled={disabled}>
              Удалить
            </button>
          )}
        </div>
      )}
    </article>
  );
}
