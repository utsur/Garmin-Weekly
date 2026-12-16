import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

@dataclass(frozen=True)
class Settings:
    garmin_email: str | None
    garmin_password: str | None
    garmin_token_dir: Path
    gemini_api_key: str
    gemini_model: str
    gemini_fallback_model: str | None
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    email_to: str


def load_settings() -> Settings:
    required = {
        "GEMINI_API_KEY": os.getenv("GEMINI_API_KEY"),
        "GEMINI_MODEL": os.getenv("GEMINI_MODEL"),
        "SMTP_HOST": os.getenv("SMTP_HOST"),
        "SMTP_USER": os.getenv("SMTP_USER"),
        "SMTP_PASSWORD": os.getenv("SMTP_PASSWORD"),
    }
    missing = [name for name, val in required.items() if not val or not val.strip()]
    if missing:
        raise ValueError(f"Missing required environment variables: {', '.join(missing)}")

    raw_port = (os.getenv("SMTP_PORT") or "").strip() or "587"
    try:
        smtp_port = int(raw_port)
    except ValueError as exc:
        raise ValueError("SMTP_PORT must be an integer between 1 and 65535.") from exc
    if not 1 <= smtp_port <= 65535:
        raise ValueError("SMTP_PORT must be an integer between 1 and 65535.")

    def value(name: str) -> str:
        configured = required[name]
        if configured is None:
            raise ValueError(f"{name} is required.")
        return configured.strip()

    smtp_user = value("SMTP_USER")
    email_to = (os.getenv("EMAIL_TO") or "").strip() or smtp_user
    raw_token_dir = (os.getenv("GARMIN_TOKEN_DIR") or "").strip() or "data/tokens"
    token_dir = Path(raw_token_dir)
    if not token_dir.is_absolute():
        token_dir = PROJECT_ROOT / token_dir
    fallback_model = (os.getenv("GEMINI_FALLBACK_MODEL") or "").strip() or None
    garmin_email = (os.getenv("GARMIN_EMAIL") or "").strip() or None
    garmin_password = (os.getenv("GARMIN_PASSWORD") or "").strip() or None

    return Settings(
        garmin_email=garmin_email,
        garmin_password=garmin_password,
        garmin_token_dir=token_dir,
        gemini_api_key=value("GEMINI_API_KEY"),
        gemini_model=value("GEMINI_MODEL"),
        gemini_fallback_model=fallback_model,
        smtp_host=value("SMTP_HOST"),
        smtp_port=smtp_port,
        smtp_user=smtp_user,
        smtp_password=value("SMTP_PASSWORD"),
        email_to=email_to,
    )
