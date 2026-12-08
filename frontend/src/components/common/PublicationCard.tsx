import { Link } from "react-router-dom";
import type { Publication } from "../../types/entities";
import { getPublicationTypeLabel } from "../../utils/publicationTypes";

export function PublicationCard({ publication }: { publication: Publication }) {
  return <article className="reader-publication-card">
    <div className="reader-publication-card__main">
      <h2>{publication.title}</h2>
      {publication.review_status !== "verified" && <p className="muted">Метаданные требуют сверки с PDF</p>}
      <p>{publication.authors.map(author => author.full_name).join(", ") || "Авторы не указаны"}</p>
      <p>{publication.year ?? "год не указан"} · {getPublicationTypeLabel(publication.publication_type)}{publication.doi ? ` · DOI: ${publication.doi}` : ""}</p>
      <div className="reader-publication-card__tags">
        {publication.topics.map(topic => <span key={`topic-${topic.id}`}>{topic.name}</span>)}
        {publication.keywords.map(keyword => <span key={`keyword-${keyword.id}`}>{keyword.name}</span>)}
      </div>
    </div>
    <Link className="button button_secondary" to={`/publications/${publication.id}`}>Открыть</Link>
  </article>;
}
