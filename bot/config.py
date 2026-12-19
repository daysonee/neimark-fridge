from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class BotSettings(BaseSettings):
    """Конфигурация Telegram-бота."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    bot_token: SecretStr = SecretStr("")
    bot_api_secret: SecretStr = SecretStr("")
    backend_base_url: str = Field(default="http://127.0.0.1:8000", min_length=1)
    mini_app_url: str = Field(default="", max_length=2048)
    request_timeout: float = Field(default=30.0, gt=0)
    notification_poll_interval: float = Field(default=5.0, gt=0)
    expiry_check_interval: float = Field(default=3600.0, gt=0)
    notification_batch_limit: int = Field(default=20, ge=1, le=100)


bot_settings: BotSettings = BotSettings()
