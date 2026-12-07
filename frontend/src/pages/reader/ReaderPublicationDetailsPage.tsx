import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";

import { documentChunksApi } from "../../api/documentChunksApi";
import { publicationsApi } from "../../api/publicationsApi";
import { sourceFilesApi } from "../../api/sourceFilesApi";
import { PageHeader } from "../../components/common/PageHeader";
import type { DocumentChunk, Publication, SourceFile } from "../../types/entities";
import { getPublicationTypeLabel } from "../../utils/publicationTypes";
import { pdfPageUrl, selectedCitationStatus } from "./AssistantSources";

function getChunkText(chunk: DocumentChunk) {
  return chunk.text ?? chunk.chunk_text ?? "";
}

function getSelectedChunkId(search: string, hash: string) {
  const params = new URLSearchParams(search);
  const chunkFromSearch = Number(params.get("chunk"));

  if (Number.isFinite(chunkFromSearch) && chunkFromSearch > 0) {
    return chunkFromSearch;
  }

  const chunkFromHash = Number(hash.replace("#chunk-", ""));

  if (Number.isFinite(chunkFromHash) && chunkFromHash > 0) {
    return chunkFromHash;
  }

  return null;
}

export function ReaderPublicationDetailsPage() {
  const { publicationId } = useParams();
  const { search, hash } = useLocation();
  const id = Number(publicationId);

  const [publication, setPublication] = useState<Publication | null>(null);
  const [chunks, setChunks] = useState<DocumentChunk[]>([]);
  const [sourceFile, setSourceFile] = useState<SourceFile | null>(null);
  const [error, setError] = useState("");
  const [chunkError, setChunkError] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [isChunksLoading, setIsChunksLoading] = useState(true);

  const selectedChunkId = useMemo(
    () => getSelectedChunkId(search, hash),
    [search, hash],
  );
  const citedVersion = new URLSearchParams(search).get("version");
  const citationStatus = selectedCitationStatus(selectedChunkId, chunks, isChunksLoading, citedVersion, sourceFile?.file_hash);
  const selectedChunk = citationStatus === "current" ? chunks.find((chunk) => chunk.id === selectedChunkId) : undefined;

  useEffect(() => {
    if (!id) return;

    setIsLoading(true);
    setIsChunksLoading(true);
    setError("");
    setChunkError("");
    setSourceFile(null);
    setChunks([]);

    publicationsApi
      .getOne(id)
      .then((data) => {
        setPublication(data);
        setIsLoading(false);

        const fileRequest = data.source_file_id
          ? sourceFilesApi.getOne(data.source_file_id).then(setSourceFile).catch(() => setSourceFile(null))
          : Promise.resolve();
        const chunksRequest = documentChunksApi
          .getAll(data.id)
          .then(setChunks)
          .catch((err) => {
            setChunks([]);
            setChunkError(
              err instanceof Error
                ? err.message
                : "Не удалось загрузить фрагменты публикации",
            );
          });
        return Promise.all([fileRequest, chunksRequest]);
      })
      .catch((err) => {
        setError(
          err instanceof Error
            ? err.message
            : "Не удалось загрузить публикацию",
        );
      })
      .finally(() => {
        setIsLoading(false);
        setIsChunksLoading(false);
      });
  }, [id]);

  useEffect(() => {
    if (!selectedChunkId || citationStatus !== "current") return;

    const target = document.getElementById(`chunk-${selectedChunkId}`);

    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [citationStatus, selectedChunkId, chunks.length]);

  if (error) {
    return <p className="error">{error}</p>;
  }

  if (isLoading || !publication) {
    return <p className="muted">Загрузка...</p>;
  }

  return (
    <section className="reader-publication-details-page">
      <PageHeader
        title={publication.title}
        description="Карточка публикации для просмотра."
        actions={
          <div className="form-actions">
            {publication.source_file_id && sourceFile?.pdf_available ? (
              <a
                className="button"
                href={pdfPageUrl(sourceFilesApi.getDownloadUrl(publication.source_file_id), selectedChunk?.page_number)}
                target="_blank"
                rel="noreferrer"
              >
                {selectedChunk?.page_number && selectedChunk.page_number > 0 ? `Открыть PDF на стр. ${selectedChunk.page_number}` : "Открыть PDF"}
              </a>
            ) : (
              <span className="muted">{isChunksLoading ? "Доступность PDF проверяется" : "PDF недоступен или не привязан"}</span>
            )}

            <Link className="button button_secondary" to="/publications">
              К списку
            </Link>
          </div>
        }
      />

      {selectedChunkId && (
        <div className="reader-source-context">
          <strong>Источник из ответа ассистента</strong>
          <span>{citationStatus === "loading" ? "Проверяем исходный фрагмент…"
            : citationStatus === "missing" ? "Исходный фрагмент удалён или изменился после переиндексации. Сохранённая цитата и версия PDF доступны в источниках ответа ассистента."
              : citationStatus === "changed" ? "Версия документа изменилась или её нельзя подтвердить. Текущие фрагменты могут отличаться от сохранённой цитаты в ответе ассистента."
                : `Открыт фрагмент #${selectedChunkId}. Он подсвечен ниже.`}</span>
          {citedVersion && <small>Версия PDF в ответе: {citedVersion}</small>}
        </div>
      )}

      <section className="card page-section details">
        <h2>Основная информация</h2>
        {publication.review_status !== "verified" && <p className="muted">Метаданные этой карточки ещё не сверены администратором с оригиналом. В строгом научном поиске публикация не используется.</p>}

        <dl>
          <dt>Год</dt>
          <dd>{publication.year ?? "—"}</dd>

          <dt>Язык</dt>
          <dd>{publication.language ?? "—"}</dd>

          <dt>Тип</dt>
          <dd>{getPublicationTypeLabel(publication.publication_type)}</dd>

          <dt>DOI</dt>
          <dd>{publication.doi ?? "—"}</dd>

          <dt>Авторы</dt>
          <dd>
            {publication.authors.map((author) => author.full_name).join(", ") ||
              "—"}
          </dd>

          <dt>Темы</dt>
          <dd>{publication.topics.map((topic) => topic.name).join(", ") || "—"}</dd>

          <dt>Ключевые слова</dt>
          <dd>
            {publication.keywords.map((keyword) => keyword.name).join(", ") ||
              "—"}
          </dd>
        </dl>
      </section>

      <section className="card page-section reader-source-fragments">
        <div className="reader-source-fragments__header">
          <div>
            <h2>Текстовые фрагменты</h2>
            <p>
              Эти фрагменты используются поиском и ассистентом как проверяемые
              источники.
            </p>
          </div>

          <span>{chunks.length} фрагментов</span>
        </div>

        {chunkError && <p className="error">{chunkError}</p>}

        {isChunksLoading ? (
          <p className="muted">Загрузка фрагментов...</p>
        ) : chunks.length > 0 ? (
          <div className="reader-source-fragments__list">
            {chunks.map((chunk) => {
              const isSelected = citationStatus === "current" && chunk.id === selectedChunkId;
              const page = typeof chunk.page_number === "number" && Number.isInteger(chunk.page_number) && chunk.page_number > 0 ? chunk.page_number : null;

              return (
                <article
                  className={
                    isSelected
                      ? "reader-source-fragment reader-source-fragment_selected"
                      : "reader-source-fragment"
                  }
                  id={`chunk-${chunk.id}`}
                  key={chunk.id}
                >
                  <div className="reader-source-fragment__header">
                    <h3>Фрагмент {chunk.chunk_index ?? chunk.id}</h3>
                    <span>{page ? `Страница ${page}` : "Страница неизвестна"}</span>
                    {isSelected && <span>Источник ответа</span>}
                  </div>

                  <p>{getChunkText(chunk)}</p>
                  {publication.source_file_id && sourceFile?.pdf_available && (
                    <a href={pdfPageUrl(sourceFilesApi.getDownloadUrl(publication.source_file_id), page)} target="_blank" rel="noreferrer">
                      {page ? `Открыть PDF на стр. ${page}` : "Открыть PDF"}
                    </a>
                  )}
                </article>
              );
            })}
          </div>
        ) : (
          <p className="empty">Текстовые фрагменты пока не созданы.</p>
        )}
      </section>
    </section>
  );
}
