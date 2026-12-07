from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AuthSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix='AUTH_', env_file='../.env', extra='ignore')
    cookie_name: str = 'ds_session'
    cookie_secure: bool = False
    session_hours: int = Field(default=12, gt=0)
    local_login_enabled: bool = False
    local_login_username: str = ''
    allowed_origins: str = 'http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000'

    @property
    def origins(self) -> set[str]:
        return {value.strip().rstrip('/') for value in self.allowed_origins.split(',') if value.strip()}


auth_settings = AuthSettings()
