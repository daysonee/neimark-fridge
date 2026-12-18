from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = Field(min_length=1)

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    bot_token: SecretStr = SecretStr("")
    jwt_secret: SecretStr = SecretStr("")
    jwt_expire_minutes: int = Field(default=1440, gt=0)
    telegram_auth_max_age: int = Field(default=3600, gt=0)


settings: Settings = Settings()
