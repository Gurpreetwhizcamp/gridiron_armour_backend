from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "Gridiron Armour API"
    secret_key: str = "local-only-change-this-secret"
    database_url: str = "sqlite:///./gridiron_demo.db"
    upload_dir: str = "uploads"
    max_upload_mb: int = 8
    payment_mode: str = "mock"
    giu_mode: str = "mock"
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
