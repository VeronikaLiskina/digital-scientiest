export interface AuthorFormData {
  full_name: string;
  organization: string;
}

export interface LaboratoryFormData {
  name: string;
  author_ids: number[];
}

export interface TopicFormData {
  name: string;
  description: string;
}

export interface KeywordFormData {
  name: string;
}

export interface PublicationFormData {
  review_status?: "unreviewed" | "needs_review" | "verified";
  external_sharing_allowed?: boolean;
  title: string;
  year: string;
  language: string;
  publication_type: string;
  doi: string;
  status: string;
  source_file_id: string;
  import_item_id?: string;
  author_ids: number[];
  topic_ids: number[];
  keyword_ids: number[];
  author_names: string;
  topic_names: string;
  keyword_names: string;
}

