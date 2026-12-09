from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    supabase_url: str
    frontend_origin: str = 'http://localhost:5173'
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')


@lru_cache
def settings():
    return Settings()
