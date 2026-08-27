from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""
    
    database_url: str
    redis_url: str
    secret_key: str
    debug: bool = False
    storage_backend: str = "local"
    storage_local_dir: str = "./uploads"
    encryption_key: str
    """Fernet key for encrypting secrets at rest (e.g. tenant-supplied LLM API keys). Separate from secret_key (JWT signing) on purpose."""
    cors_allowed_origins: list[str] = ["http://localhost:3000"]
    """Origins allowed to call the API cross-origin — the Next.js dev server by default."""
    
    class Config:
        env_file = ".env"
        case_sensitive = False


settings = Settings()
