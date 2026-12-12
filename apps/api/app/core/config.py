from functools import lru_cache
from pydantic import Field, PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file="../../.env", env_prefix="NETPULSE_", extra="ignore")
    environment: str = Field(default="development", min_length=1)
    database_url: PostgresDsn

@lru_cache
def get_settings() -> Settings:
    return Settings()
