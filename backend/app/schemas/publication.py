from typing import Literal
from pydantic import BaseModel, ConfigDict, field_validator

from app.schemas.author import AuthorRead
from app.schemas.keyword import KeywordRead
from app.schemas.topic import TopicRead


class PublicationBase(BaseModel):
    title: str
    year: int | None = None
    language: str | None = None
    publication_type: str | None = None
    doi: str | None = None
    status: str = "draft"
    source_file_id: int | None = None
    review_status: Literal["unreviewed", "needs_review", "verified"] = "unreviewed"
    external_sharing_allowed: bool = False


class PublicationCreate(PublicationBase):
    # Library articles are usable without a separate per-card approval step.
    # External calls still require the account's enabled API and consent.
    external_sharing_allowed: bool = True
    import_item_id: int | None = None

    author_ids: list[int] = []
    topic_ids: list[int] = []
    keyword_ids: list[int] = []

    # Имена из автозаполненных полей формы.
    # Они превращаются в записи справочников только на финальном сохранении.
    author_names: list[str] = []
    topic_names: list[str] = []
    keyword_names: list[str] = []


class PublicationUpdate(BaseModel):
    review_status: Literal["unreviewed", "needs_review", "verified"] | None = None
    external_sharing_allowed: bool | None = None
    title: str | None = None
    year: int | None = None
    language: str | None = None
    publication_type: str | None = None
    doi: str | None = None
    status: str | None = None
    source_file_id: int | None = None

    author_ids: list[int] | None = None
    topic_ids: list[int] | None = None
    keyword_ids: list[int] | None = None
    author_names: list[str] | None = None
    topic_names: list[str] | None = None
    keyword_names: list[str] | None = None

    @field_validator("review_status", "external_sharing_allowed")
    @classmethod
    def approval_cannot_be_null(cls, value):
        if value is None:
            raise ValueError("Approval fields cannot be null")
        return value


class PublicationRead(PublicationBase):
    id: int
    authors: list[AuthorRead] = []
    topics: list[TopicRead] = []
    keywords: list[KeywordRead] = []

    model_config = ConfigDict(from_attributes=True)
