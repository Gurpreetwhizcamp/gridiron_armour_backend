import logging
import smtplib
from email.message import EmailMessage
from html import escape
from pathlib import Path
from string import Template

from app.config import settings

TEMPLATES = Path(__file__).parent / "templates"


def render(file: str, **values: str) -> str:
    text = (TEMPLATES / file).read_text(encoding="utf-8")
    return Template(text).substitute(values)


def send_verification_email(to: str, full_name: str, link: str) -> None:
    _send(to, full_name, link, f"Verify your {settings.APP_NAME} account",
          "Thanks for signing up. Please verify your email address to activate your account.",
          "Verify my email",
          "The link expires in 24 hours. If you did not create this account, ignore this email.")


def send_reset_email(to: str, full_name: str, link: str) -> None:
    _send(to, full_name, link, f"Reset your {settings.APP_NAME} password",
          "We received a request to reset your password.",
          "Reset my password",
          "The link expires in 30 minutes. If you did not ask for this, ignore this email.")


def _send(to: str, full_name: str, link: str, subject: str,
          intro: str, button: str, footer: str) -> None:
    if not settings.SMTP_HOST:
        print(f"\n{button.upper()} LINK for {to}:\n{link}\n")
        return

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = f"{settings.APP_NAME} <{settings.MAIL_FROM or settings.SMTP_USER}>"
    message["To"] = to
    message.set_content(f"Hi {full_name},\n\n{intro}\n{link}\n\n{footer}")
    message.add_alternative(
        render("email.html", app_name=escape(settings.APP_NAME), full_name=escape(full_name),
               link=escape(link), intro=intro, button=button, footer=footer),
        subtype="html")

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as smtp:
            smtp.starttls()
            if settings.SMTP_USER:
                smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            smtp.send_message(message)
    except (smtplib.SMTPException, OSError):
        logging.getLogger("uvicorn.error").exception("Could not send email")
