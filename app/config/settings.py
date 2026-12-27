# app/config/settings.py
from pydantic_settings import BaseSettings
from pydantic import field_validator
from typing import List, Optional
import secrets

class Settings(BaseSettings):
    ENVIRONMENT: str = "development"
    PROJECT_NAME: str = "Prozlab Team"
    API_V1_PREFIX: str = "/api/v1"
    CORS_ORIGINS: Optional[str] = None
    SECRET_KEY: str = secrets.token_urlsafe(32)
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 8  # 8 days
    ALGORITHM: str = "HS256"

    # Database - These will be loaded from .env file
    DB_HOST: str
    DB_PORT: str
    DB_NAME: str
    DB_USER: str
    DB_PASSWORD: str
    DB_DIALECT: str = "mysql"
    DATABASE_URL: Optional[str] = None

    # Email
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: Optional[int] = None
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    EMAIL_FROM: Optional[str] = None
    MAIL_SUPPORT: Optional[str] = None
    # Who is emailed about each new client request, separated by commas
    REQUEST_NOTIFY_EMAILS: str = "hello@prozlab.com,alex@mista.io"
    # Slack invite link emailed to a professional once they are verified. Leave empty to send none.
    SLACK_EXPERT_INVITE_URL: Optional[str] = None
    # Slack app token (xoxb-...) used to message a professional about a new assignment. Needs the bot
    # scopes chat:write, users:read and users:read.email. Leave empty to send the email only.
    SLACK_BOT_TOKEN: Optional[str] = None

    # Twilio
    TWILIO_ACCOUNT_SID: Optional[str] = None
    TWILIO_AUTH_TOKEN: Optional[str] = None
    TWILIO_PHONE_NUMBER: Optional[str] = None

    # OTP
    OTP_EXPIRE_MINUTES: int = 5
    OTP_LENGTH: int = 6
    MAX_OTP_ATTEMPTS: int = 3

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"

    # Verification
    VERIFICATION_TOKEN_EXPIRE_HOURS: int = 24
    ENFORCE_EMAIL_VERIFICATION: bool = True

    # File storage
    UPLOAD_DIR: str = "uploads"
    MAX_FILE_SIZE: int = 5_242_880
    ALLOWED_IMAGE_TYPES: List[str] = ["jpg", "jpeg", "png", "gif"]
    STORAGE_TYPE: str = "local"
    AWS_ACCESS_KEY_ID: Optional[str] = None
    AWS_SECRET_ACCESS_KEY: Optional[str] = None
    AWS_BUCKET_NAME: Optional[str] = None
    CLOUDINARY_CLOUD_NAME: Optional[str] = None
    CLOUDINARY_API_KEY: Optional[str] = None
    CLOUDINARY_API_SECRET: Optional[str] = None

    # Rate limiting
    RATE_LIMIT_PER_MINUTE: int = 60

    # Claude (Anthropic API) for AI features: CV parsing, profile review, matching
    ANTHROPIC_API_KEY: Optional[str] = None
    # Send 'finish your profile' reminders automatically (daily job: app/scripts/send_profile_reminders.py)
    PROFILE_REMINDERS_AUTO: bool = False
    # Deprecated: AI moved to Claude; kept so an existing .env still loads
    OPENAI_API_KEY: Optional[str] = None

    # Public URLs (production email links)
    API_PUBLIC_URL: str = "https://api.prozlab.com"
    APP_URL: str = "https://prozlab.com"
    BRAND_LOGO_URL: str = "https://prozlab.com/images/prozlab-logo.png"
    BRAND_GREEN: str = "#2EAD5C"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = True
        extra = "ignore"  # Ignore extra fields in .env file

    @field_validator("ALLOWED_IMAGE_TYPES", mode="before")
    @classmethod
    def _split_image_types(cls, v):
        if isinstance(v, str):
            return [item.strip() for item in v.split(",") if item.strip()]
        return v
    @property
    def allowed_image_types(self) -> List[str]:
        # split it on commas at runtime
        return [s.strip() for s in self.ALLOWED_IMAGE_TYPES.split(",") if s.strip()]

    @property
    def get_database_url(self) -> str:
        if self.DATABASE_URL:
            return self.DATABASE_URL

        from urllib.parse import quote_plus

        password = quote_plus(self.DB_PASSWORD)
        dialect = self.DB_DIALECT.lower()

        if dialect in {"mysql", "mariadb"}:
            return (
                f"mysql+pymysql://{self.DB_USER}:{password}"
                f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}?charset=utf8mb4"
            )

        return (
            f"postgresql+psycopg2://{self.DB_USER}:{password}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
        )

    def is_sms_enabled(self) -> bool:
        return all([self.TWILIO_ACCOUNT_SID, self.TWILIO_AUTH_TOKEN, self.TWILIO_PHONE_NUMBER])

    def is_email_enabled(self) -> bool:
        return all([self.SMTP_HOST, self.SMTP_PORT, self.SMTP_USER, self.SMTP_PASSWORD, self.EMAIL_FROM])

# at the very bottom:
settings = Settings()

# Debug: Print loaded values (remove this in production)
if __name__ == "__main__":
    print("=== Settings Debug ===")
    print(f"DB_HOST: {settings.DB_HOST}")
    print(f"DB_PORT: {settings.DB_PORT}")
    print(f"DB_NAME: {settings.DB_NAME}")
    print(f"DB_USER: {settings.DB_USER}")
    print(f"DB_PASSWORD: {settings.DB_PASSWORD}")
    print(f"Database URL: {settings.get_database_url}")
    print("=====================")
