import { createElement, useEffect, useState, type ReactElement } from "react";

import type { AssistantSource } from "../../api/assistantApi";

interface AssistantSourcesProps {
  sources: AssistantSource[];
  getSourceFile?: (id: number) => Promise<CitationFile>;
  getPdfUrl?: (id: number) => string;
}

export function sourceLink(source: AssistantSource) {
  const version = source.source_file_hash ? `&version=${encodeURIComponent(source.source_file_hash)}` : "";
  return `/publications/${source.publication_id}?chunk=${source.chunk_id}${version}`;
}

export interface CitationFile {
  pdf_available: boolean;
  file_hash?: string | null;
}

export function pdfPageUrl(url: string, page?: number | null) {
  return typeof page === "number" && Number.isInteger(page) && page > 0 ? `${url}#page=${page}` : url;
}

export function citationAvailability(source: AssistantSource, file?: CitationFile | null) {
  if (!source.source_file_id || file === null) return "unavailable";
  if (file === undefined) return "checking";
  if (!file.pdf_available) return "unavailable";
  if (source.source_file_hash && source.source_file_hash !== file.file_hash) return "changed";
  return "available";
}

export function selectedCitationStatus(
  chunkId: number | null, chunks: { id: number }[], loading: boolean,
  version?: string | null, currentVersion?: string | null,
) {
  if (!chunkId) return "none";
  if (loading) return "loading";
  if (!chunks.some((chunk) => chunk.id === chunkId)) return "missing";
  if (version && version !== currentVersion) return "changed";
  return "current";
}

function CitationEvidence({ source, getSourceFile, getPdfUrl }: Omit<AssistantSourcesProps, "sources"> & { source: AssistantSource }) {
  const [file, setFile] = useState<CitationFile | null | undefined>();
  useEffect(() => {
    let active = true;
    setFile(undefined);
    if (source.source_file_id && getSourceFile) {
      getSourceFile(source.source_file_id).then(
        (value) => { if (active) setFile(value); },
        () => { if (active) setFile(null); },
      );
    }
    return () => { active = false; };
  }, [source.source_file_id, source.source_file_hash, getSourceFile]);
  const availability = citationAvailability(source, file);
  const page = typeof source.page_number === "number" && Number.isInteger(source.page_number) && source.page_number > 0
    ? source.page_number : null;
  return createElement(
    "li", null,
    createElement("a", { href: sourceLink(source), target: "_blank", rel: "noopener noreferrer" },
      source.publication_title || `Публикация #${source.publication_id}`),
    createElement("span", null, `Фрагмент ${source.chunk_index} · ${page ? `стр. ${page}` : "Страница неизвестна"}`),
    availability === "available" && getPdfUrl && source.source_file_id
      ? createElement("a", { href: pdfPageUrl(getPdfUrl(source.source_file_id), page), target: "_blank", rel: "noopener noreferrer" },
        page ? `Открыть PDF на стр. ${page}` : "Открыть PDF")
      : createElement("span", { className: "muted" },
        availability === "changed" ? "Версия PDF отличается или неизвестна; сверяйте сохранённую цитату."
          : availability === "unavailable" ? "PDF недоступен или удалён."
            : "Доступность PDF проверяется."),
    source.quote
      ? createElement("details", null,
        createElement("summary", null, "Сохранённая цитата"),
        createElement("blockquote", null, source.quote),
        createElement("small", null, `Версия PDF: ${source.source_file_hash || "неизвестна"}`))
      : createElement("p", { className: "muted" }, "Снимок цитаты не сохранён. После переиндексации исходный фрагмент может быть недоступен."),
  );
}

export function uniqueAssistantSources(sources: AssistantSource[]) {
  const uniqueSources = new Map<string, AssistantSource>();

  sources.forEach((source) => {
    if (!uniqueSources.has(source.source_id)) {
      uniqueSources.set(source.source_id, source);
    }
  });

  return Array.from(uniqueSources.values());
}

export function AssistantSources({
  sources,
  getSourceFile,
  getPdfUrl,
}: AssistantSourcesProps): ReactElement | null {
  const uniqueSources = uniqueAssistantSources(sources);

  if (uniqueSources.length === 0) {
    return null;
  }

  return createElement(
    "section",
    {
      className: "chat-message__sources",
      "aria-label": "Источники",
    },
    createElement("strong", null, "Источники"),
    createElement(
      "ol",
      null,
      uniqueSources.map((source) =>
        createElement(CitationEvidence, { key: source.source_id, source, getSourceFile, getPdfUrl }),
      ),
    ),
  );
}
