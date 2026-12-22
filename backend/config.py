"""Process-wide configuration, read once from the environment."""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The project behind the Dulidan account, shared by all Dulidan apps. Both values are public.
DULIDAN_SUPABASE_URL = "https://oltvnlvyfhhlfoiytgoa.supabase.co"
DULIDAN_SUPABASE_KEY = "sb_publishable_PJFNgkv5DSSUpgxoOMMJ_A_pWm2YmrP"


def split_names(value: str) -> list[str]:
    return [name.strip() for name in value.split(",") if name.strip()]


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    host: str = "0.0.0.0"
    port: int = 8080
    # The built web app. Empty when something else serves it, such as Vite or nginx.
    web_dir: Path | None = None

    metadata_provider: Literal["deezer", "itunes", "spotify"] = "deezer"
    metadata_fallback: str = "itunes"
    audio_chain: str = "youtube,soundcloud"
    # Service that creates PO tokens for the yt-dlp plugin. Downloads also work without it.
    youtube_pot_url: str = "http://127.0.0.1:4416"

    # Optional, only used when Spotify is chosen as a source or for importing from it.
    spotify_client_id: str = ""
    spotify_client_secret: str = ""
    spotify_redirect_uri: str = "http://127.0.0.1:8080/api/auth/spotify/callback"

    # Hours between two visits that keep the YouTube sign-in alive, 0 switches them off.
    cookies_heartbeat_hours: float = Field(default=6, ge=0)
    # Where the sign-in window appears on machines without a screen.
    novnc_host: str = "127.0.0.1"
    novnc_port: int = 6080

    cache_max_gb: float = 20.0
    max_concurrent_downloads: int = Field(default=3, ge=1, le=20)
    data_dir: Path = Path("./data")
    cache_dir: Path = Path("./cache")
    cookies_dir: Path = Path("./cookies")

    auth_provider: Literal["local", "supabase"] = "supabase"
    # Empty means the Dulidan account.
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_jwks_url: str = ""
    invites_required: bool = False
    # Only this account can become the administrator. Empty means the first one.
    admin_email: str = ""
    # Set when the app has its own address on the internet, see `docker-compose.yml`.
    public_domain: str = ""

    @field_validator("web_dir", mode="before")
    @classmethod
    def _no_web_dir(cls, value: object) -> object:
        """An empty path would mean the working directory, with database and cookies in it."""
        return value or None

    @model_validator(mode="after")
    def _no_public_server_without_accounts(self) -> Self:
        if self.public_domain and self.auth_provider == "local":
            raise ValueError("PUBLIC_DOMAIN needs accounts, set AUTH_PROVIDER=supabase")
        return self

    @model_validator(mode="after")
    def _dulidan_account(self) -> Self:
        if not self.supabase_url:
            self.supabase_url = DULIDAN_SUPABASE_URL
            self.supabase_anon_key = DULIDAN_SUPABASE_KEY
        return self

    @property
    def metadata_fallback_list(self) -> list[str]:
        return split_names(self.metadata_fallback)

    @property
    def database_path(self) -> Path:
        return self.data_dir / "dulidan.db"

    @property
    def cache_max_bytes(self) -> int:
        return int(self.cache_max_gb * 1024**3)


@lru_cache
def get_config() -> Config:
    return Config()
