"""SMTP + reusable Jinja2 HTML templates. Every attempt is logged in email_logs."""
import logging
import smtplib
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import EmailLog
from app.services.settings_service import all_settings

log = logging.getLogger("email")
_env = Environment(loader=FileSystemLoader(Path(__file__).parent.parent / "templates" / "email"),
                   autoescape=select_autoescape(["html"]))

SUBJECTS = {
    "verify_email": "Verify your email address",
    "reset_password": "Reset your password",
    "order_confirmation": "Your order is confirmed",
    "payment_confirmation": "Payment received",
    "order_status": "Your order status was updated",
}


def send_email(to_email: str, template: str, context: dict, subject: str | None = None) -> None:
    """Run via BackgroundTasks. Never raises (failures are logged)."""
    subject = subject or SUBJECTS.get(template, "Notification")
    status, error = "sent", None
    try:
        with SessionLocal() as db:
            s = all_settings(db)
        ctx = {"store_name": s["store_name"], "support_email": s["support_email"], **context}
        html = _env.get_template(f"{template}.html").render(**ctx)
        if not settings.SMTP_HOST:
            status, error = "skipped", "SMTP not configured"
        else:
            msg = EmailMessage()
            msg["Subject"], msg["To"] = subject, to_email
            msg["From"] = formataddr((settings.MAIL_FROM_NAME, settings.MAIL_FROM_EMAIL))
            msg.set_content("Please view this email in an HTML-capable client.")
            msg.add_alternative(html, subtype="html")
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as smtp:
                if settings.SMTP_USE_TLS:
                    smtp.starttls()
                if settings.SMTP_USERNAME:
                    smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                smtp.send_message(msg)
    except Exception as exc:  # noqa: BLE001
        status, error = "failed", str(exc)[:500]
        log.exception("Email send failed")
    try:
        with SessionLocal() as db:
            db.add(EmailLog(to_email=to_email, template=template, subject=subject, status=status, error=error))
            db.commit()
    except Exception:  # noqa: BLE001
        log.exception("Could not write email log")
