from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=1024)


class LocalLoginRequest(BaseModel):
    user_id: int | None = Field(default=None, gt=0)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    full_name: str | None = None
    position: str | None = None
    laboratory_id: int | None = None
    role: Literal['researcher', 'curator']
    is_active: bool


class AuthResponse(BaseModel):
    user: UserRead
    csrf_token: str
