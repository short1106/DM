"""Process-wide configuration, read once from the environment."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    spotify_client_id: str = ""
    spotify_client_secret: str = ""
    spotify_redirect_uri: str = "http://127.0.0.1:8080/api/auth/spotify/callback"

    cache_max_gb: float = 10.0
    data_dir: Path = Path("./data")
    cache_dir: Path = Path("./cache")
    cookies_dir: Path = Path("./cookies")

    auth_provider: Literal["local", "supabase"] = "local"
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_jwks_url: str = ""

    @property
    def database_path(self) -> Path:
        return self.data_dir / "dulidan.db"

    @property
    def cache_max_bytes(self) -> int:
        return int(self.cache_max_gb * 1024**3)


@lru_cache
def get_config() -> Config:
    return Config()
