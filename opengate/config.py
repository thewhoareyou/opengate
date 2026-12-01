"""Environment-driven configuration. All secrets come from env vars or .env."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool = False) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


class Settings:
    def __init__(self) -> None:
        self.db_path = os.environ.get("OPENGATE_DB_PATH", str(BASE_DIR / "opengate.db"))
        # resident photos live beside the database — one data directory to back up
        self.photos_dir = os.environ.get(
            "OPENGATE_PHOTOS_DIR", str(Path(self.db_path).resolve().parent / "photos")
        )
        self.secret_key = os.environ.get("OPENGATE_SECRET_KEY", "")
        if not self.secret_key:
            if _bool("OPENGATE_DEV_MODE", False):
                self.secret_key = "dev-insecure-key"
            else:
                raise RuntimeError(
                    "OPENGATE_SECRET_KEY is not set. Generate one with: "
                    "python3 -c \"import secrets; print(secrets.token_hex(32))\""
                )
        self.community_name = os.environ.get("OPENGATE_COMMUNITY_NAME", "Our Community")
        self.session_max_age_days = int(os.environ.get("OPENGATE_SESSION_DAYS", "14"))
        self.secure_cookies = _bool("OPENGATE_SECURE_COOKIES", False)

        # SMTP (optional). If host is blank, email is disabled and logged instead.
        self.smtp_host = os.environ.get("SMTP_HOST", "")
        self.smtp_port = int(os.environ.get("SMTP_PORT", "587"))
        self.smtp_user = os.environ.get("SMTP_USER", "")
        self.smtp_password = os.environ.get("SMTP_PASSWORD", "")
        self.smtp_from = os.environ.get("SMTP_FROM", self.smtp_user)

        # VAPID contact for web push (required by the protocol; any mailto works)
        self.vapid_contact = os.environ.get("OPENGATE_VAPID_CONTACT", "mailto:admin@opengate.local")

        # ntfy.sh push notifications (optional). Residents pick their own topics.
        self.ntfy_base_url = os.environ.get("NTFY_BASE_URL", "https://ntfy.sh").rstrip("/")

        # Base URL used in notification emails (so links work). Optional.
        self.public_base_url = os.environ.get("OPENGATE_BASE_URL", "").rstrip("/")

    @property
    def email_enabled(self) -> bool:
        return bool(self.smtp_host)


settings = Settings()
