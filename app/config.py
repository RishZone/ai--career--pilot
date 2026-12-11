from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "sqlite:///./career.db"
    jwt_secret: str = Field(min_length=32)
    openai_api_key: str = ""
    openai_base_url: str | None = None
    llm_model: str = "gpt-4o-mini"
    token_minutes: int = 60
    daily_total: int = 50
    hourly_analyses: int = 10


settings = Settings()
