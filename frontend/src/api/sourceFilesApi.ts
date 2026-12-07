import { API_BASE_URL, apiClient } from "./client";
import type { SourceFile } from "../types/entities";

export type StartPdfProcessingResult = {
  task_id: string | null;
  source_file_id: number;
  status: "queued" | "processing" | "completed" | "failed" | string;
};

export type CatalogMatch = {
  id: number;
  name: string;
  extracted_name?: string;
};

export type ExtractedPublicationMetadata = {
  title?: string | null;
  title_source?: "pdf" | "ocr" | "ai" | "filename" | "unknown" | string;
  title_confidence?: "high" | "medium" | "low" | string;
  title_warning?: string | null;
  metadata_warnings?: string[];
  year?: number | null;
  language?: string | null;
  publication_type?: string | null;
  doi?: string | null;
  authors: string[];
  keywords: string[];
  keywords_source?: "explicit" | "suggested" | "none";
  topics: string[];
  matched_author_ids?: number[];
  matched_authors?: CatalogMatch[];
  new_authors?: string[];
  unverified_authors?: string[];
  matched_topic_ids?: number[];
  matched_topics?: CatalogMatch[];
  new_topics?: string[];
  matched_keyword_ids?: number[];
  matched_keywords?: CatalogMatch[];
  new_keywords?: string[];
};

export type SourceFileMetadataPreview = {
  status: "metadata_extracted" | "metadata_error" | "duplicate_file" | string;
  file_hash: string;
  review_status?: "needs_review" | "manual_entry" | "blocked" | string;
  duplicate_source_file_id?: number | null;
  message?: string | null;
  extracted?: ExtractedPublicationMetadata | null;
};

export const sourceFilesApi = {
  getAll: () => apiClient.get<SourceFile[]>("/source-files"),
  getOne: (id: number) => apiClient.get<SourceFile>(`/source-files/${id}`),
  upload: (file: File) => {
    const formData = new FormData();
    formData.append("file", file);

    return apiClient.postForm<SourceFile>("/source-files/upload", formData);
  },
  extractMetadata: (file: File) => {
    const formData = new FormData();
    formData.append("file", file);

    return apiClient.postForm<SourceFileMetadataPreview>(
      "/source-files/extract-metadata",
      formData,
    );
  },
  extractStoredMetadata: (id: number) =>
    apiClient.post<SourceFileMetadataPreview>(
      `/source-files/${id}/extract-metadata`,
      {},
    ),
  delete: (id: number) => apiClient.delete<void>(`/source-files/${id}`),
  process: (sourceFileId: number) =>
    apiClient.post<StartPdfProcessingResult>(
      `/source-files/${sourceFileId}/process`,
      {},
    ),
  startProcessing: (sourceFileId: number) =>
    apiClient.post<StartPdfProcessingResult>(
      `/source-files/${sourceFileId}/process/start`,
      {},
    ),
  getDownloadUrl: (id: number) => `${API_BASE_URL}/source-files/${id}/download`,
};
