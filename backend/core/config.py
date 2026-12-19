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
    llm_api_key: SecretStr = SecretStr("")
    gigachat_scope: str = "GIGACHAT_API_B2B"
    gigachat_model: str = "GigaChat-2"
    gigachat_timeout: float = Field(default=30.0, gt=0)
    gigachat_ca_bundle: str = "certs/russian_trusted_root_ca.pem"
    gigachat_image_model: str = "GigaChat-2-Pro"
    bot_api_secret: SecretStr = SecretStr("")


settings: Settings = Settings()
