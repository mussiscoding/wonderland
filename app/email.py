import logging
import smtplib
from email.message import EmailMessage
from email.utils import make_msgid

from app.config import settings

logger = logging.getLogger(__name__)


def send_magic_link(to_email: str, link_url: str) -> None:
    """Send a magic-link email. Raises smtplib.SMTPException on failure."""
    msg = EmailMessage()
    msg["Subject"] = "Sign in to Wonderland"
    msg["From"] = f"Wonderland <{settings.gmail_address}>"
    msg["To"] = to_email
    domain = settings.gmail_address.split("@")[-1] if settings.gmail_address else "wonderland.local"
    msg["Message-ID"] = make_msgid(domain=domain)
    msg.set_content(
        f"Click to sign in (valid 15 minutes):\n\n{link_url}\n\n"
        "Didn't request this? Ignore this email."
    )
    with smtplib.SMTP("smtp.gmail.com", 587) as s:
        s.starttls()
        s.login(settings.gmail_address, settings.gmail_app_password)
        s.send_message(msg)
    logger.info("magic_link_sent")
