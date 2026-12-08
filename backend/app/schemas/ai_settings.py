from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, SecretStr


class AISettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["groq", "openai", "openrouter", "api"] = "groq"
    base_url: str = Field(default="https://api.groq.com/openai/v1", max_length=2048)
    model: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9._:/-]+$")
    api_key: SecretStr | None = Field(default=None, max_length=4096)
    enabled: bool = False
    # Accepted for old clients and stored configuration; these flags are ignored.
    external_transmission_enabled: bool = False
    metadata_ai_enabled: bool = False
