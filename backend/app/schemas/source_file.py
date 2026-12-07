from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.pdf_file_access import resolve_managed_pdf_path


class SourceFileBase(BaseModel):
    file_name: str
    file_type: str
    file_hash: str | None = None
    pdf_quality: str | None = None
    has_figures: bool = False
    has_tables: bool = False
    processing_status: str = "new"
    processing_task_id: str | None = None
    comment: str | None = None


class SourceFileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: str | None = None


class SourceFileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: str | None = None


class SourceFileRead(SourceFileBase):
    id: int
    pdf_available: bool = False

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="before")
    @classmethod
    def report_pdf_availability(cls, value):
        if isinstance(value, dict):
            data = dict(value)
            file_path = data.pop("file_path", None)
        else:
            file_path = getattr(value, "file_path", None)
            data = {field: getattr(value, field) for field in cls.model_fields if hasattr(value, field)}
        if file_path:
            try:
                resolve_managed_pdf_path(file_path)
                data["pdf_available"] = True
            except HTTPException:
                data["pdf_available"] = False
        return data


class PdfProcessingTaskRead(BaseModel):
    task_id: str | None
    source_file_id: int
    status: str


class CatalogMatchRead(BaseModel):
    id: int
    name: str
    extracted_name: str


class ExtractedPublicationMetadataRead(BaseModel):
    title: str | None = None
    title_source: str = "unknown"
    title_confidence: str = "low"
    title_warning: str | None = None
    metadata_warnings: list[str] = Field(default_factory=list)
    year: int | None = None
    language: str | None = None
    publication_type: str | None = "article"
    doi: str | None = None

    # Все извлеченные значения после нормализации.
    authors: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    keywords_source: str = "none"
    topics: list[str] = Field(default_factory=list)

    # Уже существующие записи справочников. Frontend может сразу отметить эти id
    # в MultiSelect, не создавая дубли.
    matched_authors: list[CatalogMatchRead] = Field(default_factory=list)
    matched_author_ids: list[int] = Field(default_factory=list)
    new_authors: list[str] = Field(default_factory=list)
    unverified_authors: list[str] = Field(default_factory=list)

    matched_keywords: list[CatalogMatchRead] = Field(default_factory=list)
    matched_keyword_ids: list[int] = Field(default_factory=list)
    new_keywords: list[str] = Field(default_factory=list)

    matched_topics: list[CatalogMatchRead] = Field(default_factory=list)
    matched_topic_ids: list[int] = Field(default_factory=list)
    new_topics: list[str] = Field(default_factory=list)


class SourceFileMetadataPreview(BaseModel):
    status: str
    file_hash: str
    review_status: str = "manual_entry"
    duplicate_source_file_id: int | None = None
    message: str | None = None
    extracted: ExtractedPublicationMetadataRead | None = None
