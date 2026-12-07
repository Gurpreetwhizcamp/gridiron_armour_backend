from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    APP_NAME: str = "GRIDIRON ARMOUR API"
    ENV: str = "development"
    BASE_URL: str = "http://localhost:8000"
    CORS_ORIGINS: list[str] = ["*"]

    DATABASE_URL: str = "mysql+pymysql://app_user:app_pass@localhost:3306/uniform_app?charset=utf8mb4"
    GIU_DATABASE_URL: str | None = None
    GIU_AUTH_URL: str | None = None
    GIU_AUTH_TIMEOUT: int = 10

    JWT_SECRET: str = "change-me"
    ACCESS_TOKEN_MINUTES: int = 15
    REFRESH_TOKEN_DAYS: int = 30
    REQUIRE_EMAIL_VERIFICATION: bool = True
    GOOGLE_CLIENT_IDS: list[str] = []
    APPLE_CLIENT_ID: str | None = None
    EMAIL_VERIFY_URL: str = "http://localhost:3000/verify-email"
    PASSWORD_RESET_URL: str = "http://localhost:3000/reset-password"

    STRIPE_SECRET_KEY: str = ""
    STRIPE_PUBLISHABLE_KEY: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""

    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_USE_TLS: bool = True
    MAIL_FROM_NAME: str = "GRIDIRON ARMOUR"
    MAIL_FROM_EMAIL: str = "no-reply@example.com"

    FCM_CREDENTIALS_FILE: str | None = None

    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_MB: int = 10

    SEED_ADMIN_EMAIL: str = "admin@example.com"
    SEED_ADMIN_PASSWORD: str = "ChangeMe123!"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
