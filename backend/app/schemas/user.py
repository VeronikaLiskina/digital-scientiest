from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator, model_validator
from app.schemas.auth import UserRead
from app.schemas.author import AuthorRead


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255, pattern=r"^\S+$")]
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None = None
    password: SecretStr = Field(min_length=12, max_length=1024)
    role: Literal["researcher", "curator"]
    is_author: bool = False
    author_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def author_requires_intent(self):
        if self.author_id is not None and not self.is_author:
            raise ValueError("Выберите авторство перед привязкой автора")
        return self

    @field_validator("password")
    @classmethod
    def reject_blank_password(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("Пароль не должен состоять из пробелов")
        return value


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["researcher", "curator"] | None = None
    is_active: bool | None = None
    is_author: bool | None = None
    author_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def non_null_flags(self):
        if any(getattr(self, name) is None for name in self.model_fields_set - {"author_id"}):
            raise ValueError("Роль и флаги не могут быть пустыми")
        return self


class AuthorshipUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_author: bool
    confirm_unlink: bool = False


class ClaimCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    author_id: int = Field(gt=0)


class ClaimReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approved", "rejected"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None

    @model_validator(mode="after")
    def rejection_needs_reason(self):
        if self.decision == "rejected" and not self.reason:
            raise ValueError("Укажите причину отклонения")
        return self


class ClaimRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    author_id: int | None
    author_name: str
    status: Literal["pending", "approved", "rejected", "cancelled"]
    reason: str | None
    reviewer_id: int | None
    created_at: datetime
    reviewed_at: datetime | None


class ClaimQueueRead(ClaimRead):
    username: str
    full_name: str | None
    user_active: bool


class AccountRead(UserRead):
    is_author: bool
    author: AuthorRead | None
    authorship_status: Literal["not_author", "unlinked", "pending", "confirmed", "rejected"]
    claim: ClaimRead | None
