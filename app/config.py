from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str
    SECRET_KEY: str = Field(min_length=32)
    APP_NAME: str = "Gridiron Armour"
    APP_BASE_URL: str = "http://127.0.0.1:8000"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    MAIL_FROM: str = ""

    GOOGLE_CLIENT_IDS: str = ""
    APPLE_CLIENT_IDS: str = ""
    GIU_VERIFY_URL: str = ""

    UPLOAD_DIR: str = "uploads"
    MAX_PHOTO_MB: int = 5
    MAX_DESIGN_FILE_MB: int = 10  # design preview PNG, logo and sponsor images


settings = Settings()
