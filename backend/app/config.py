from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", extra="ignore")

    database_url: str = f"sqlite:///{DATA_DIR / 'finance.db'}"
    base_currency: str = "EUR"
    # PSD2 banks allow ~4 unattended syncs/day; 8h keeps headroom for manual syncs.
    sync_interval_hours: int = 8

    # Encryption key for credentials at rest. Auto-generated into data/.fernet.key if unset.
    fernet_key: str | None = None

    # Enable Banking (https://enablebanking.com) application credentials.
    enable_banking_app_id: str | None = None
    enable_banking_private_key_path: str | None = None
    # Must exactly match a redirect URL registered on the Enable Banking application
    # (Enable Banking only accepts https:// schemes).
    enable_banking_redirect_url: str = "https://localhost:3000/api/enablebanking/callback"
    enable_banking_country: str = "IT"

    # Scalable Capital's official program (https://github.com/ScalableCapital/scalable-cli).
    scalable_cli_path: str = "data/scalable-cli/scalable-cli.exe"

    frontend_origin: str = "http://localhost:5173"

    # AI advisor LLM provider: groq | gemini | mistral | openrouter | ollama | anthropic.
    # Groq's free tier works out of the box; switching providers is env-only.
    advisor_provider: str = "groq"
    advisor_model: str | None = None  # override the provider's default model
    advisor_api_key: str | None = None
    advisor_base_url: str | None = None  # override the provider's base URL


settings = Settings()
DATA_DIR.mkdir(parents=True, exist_ok=True)
