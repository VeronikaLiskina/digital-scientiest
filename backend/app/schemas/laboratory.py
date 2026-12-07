from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, StringConstraints, field_validator

from app.schemas.author import AuthorRead


LaboratoryName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class LaboratoryCreate(BaseModel):
    name: LaboratoryName
    author_ids: list[PositiveInt] = Field(default_factory=list)


class LaboratoryUpdate(BaseModel):
    name: LaboratoryName | None = None
    author_ids: list[PositiveInt] | None = None

    @field_validator("name", "author_ids")
    @classmethod
    def reject_explicit_null(cls, value):
        if value is None:
            raise ValueError("Поле не может быть null")
        return value


class LaboratoryRead(BaseModel):
    id: int
    name: str
    authors: list[AuthorRead]

    model_config = ConfigDict(from_attributes=True)
