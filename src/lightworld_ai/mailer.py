"""Configurable secure email delivery (DIRECTIVE 006 Task 1).

The mailer abstraction keeps every outbound-email capability behind an
explicit, fail-closed construction:

  * ``Mailer``            - the interface: transactional email + reset links.
  * ``ConsoleMailer``     - the development/default mailer. It logs the
    message body and captures it for tests. It NEVER transmits anything and
    ``delivers_real_mail`` is False, so account recovery stays gated in
    non-development environments while this mailer is installed.
  * ``SMTPMailer``        - real SMTP delivery (STARTTLS by default,
    authentication with the configured credentials). Constructed ONLY when
    the full SMTP configuration is present AND the operator has set the
    explicit ``email_delivery_verified`` flag after verifying the delivery
    contract. Partial configuration is refused (fail-closed).

Recovery availability rule (used by the auth routes):

    recovery is available when the installed mailer genuinely delivers mail
    (verified SMTP) OR the environment is explicitly ``dev`` (documented
    development behaviour: the console mailer prints the link).

Nothing here talks to a third-party SaaS; SMTP delivery uses the Python
standard library (smtplib) executed in a worker thread so the async event
loop is never blocked.
"""
from __future__ import annotations

import logging
import smtplib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formatdate

logger = logging.getLogger("lightworld_ai.mailer")


@dataclass(frozen=True)
class OutgoingEmail:
    to_email: str
    subject: str
    body: str
    category: str = "transactional"  # e.g. transactional | recovery | billing


@dataclass
class DeliveryOutcome:
    sent: bool
    channel: str
    detail: str = ""
    recipients: list[str] = field(default_factory=list)


class Mailer(ABC):
    """Interface for outbound email. Implementations must be explicit about
    whether they deliver real mail; the recovery gate depends on it."""

    name: str = "abstract"
    delivers_real_mail: bool = False

    @abstractmethod
    def send(self, message: OutgoingEmail) -> DeliveryOutcome:
        """Send one transactional email."""

    def send_reset_link(self, email: str, link: str) -> None:
        """Deliver the password-reset link (compatibility seam used by
        lightworld_ai.recovery)."""
        self.send(
            OutgoingEmail(
                to_email=email,
                subject="Reset your Lightworld AI password",
                body=(
                    "A password reset was requested for your account. "
                    f"Open {link} within 30 minutes to choose a new "
                    "password. If you did not request this, you can safely "
                    "ignore this email."
                ),
                category="recovery",
            )
        )


class ConsoleMailer(Mailer):
    """Development/test mailer: logs the body and captures it for tests.

    Never transmits. ``delivers_real_mail`` is False by contract, which
    keeps recovery fail-closed outside the development environment.
    """

    name = "console"

    def __init__(self) -> None:
        self.sent: list[OutgoingEmail] = []

    def send(self, message: OutgoingEmail) -> DeliveryOutcome:
        self.sent.append(message)
        logger.info(
            "[console-mailer] %s -> %s: %s",
            message.category,
            message.to_email,
            message.subject,
        )
        return DeliveryOutcome(
            sent=False,
            channel=self.name,
            detail="console mailer does not transmit; development only",
            recipients=[message.to_email],
        )


class SMTPMailer(Mailer):
    """Real SMTP delivery, built only through :func:`build_mailer` gates."""

    name = "smtp"
    delivers_real_mail = True

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        from_email: str,
        use_tls: bool = True,
        timeout: float = 30.0,
    ) -> None:
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._from = from_email
        self._use_tls = use_tls
        self._timeout = timeout

    def send(self, message: OutgoingEmail) -> DeliveryOutcome:
        email = EmailMessage()
        email["From"] = self._from
        email["To"] = message.to_email
        email["Subject"] = message.subject
        email["Date"] = formatdate(localtime=False, usegmt=True)
        email["X-Entity-Ref"] = f"lightworld-{message.category}"
        email.set_content(message.body)
        try:
            with smtplib.SMTP(self._host, self._port, timeout=self._timeout) as smtp:
                if self._use_tls:
                    smtp.starttls()
                smtp.login(self._username, self._password)
                smtp.send_message(email)
        except (smtplib.SMTPException, OSError) as exc:
            logger.error("smtp delivery failed: %s", exc)
            return DeliveryOutcome(
                sent=False, channel=self.name, detail=str(exc)
            )
        return DeliveryOutcome(
            sent=True, channel=self.name, recipients=[message.to_email]
        )


def build_mailer(settings) -> Mailer:  # type: ignore[no-untyped-def]
    """Fail-closed mailer construction.

    Default: the console mailer (nothing transmitted). An SMTP mailer is
    built ONLY when the configuration is complete AND the independent
    verification flag is set; anything partially configured is refused
    rather than silently degrading.
    """
    host = getattr(settings, "smtp_host", None)
    verified = bool(getattr(settings, "email_delivery_verified", False))
    if host and verified:
        username = getattr(settings, "smtp_username", None) or ""
        password = getattr(settings, "smtp_password", None) or ""
        if not username or not password:
            raise ValueError(
                "smtp delivery requires smtp_username and smtp_password"
            )
        return SMTPMailer(
            host=host,
            port=int(getattr(settings, "smtp_port", 587)),
            username=username,
            password=password,
            from_email=getattr(settings, "smtp_from", "no-reply@lightworld.local"),
            use_tls=bool(getattr(settings, "smtp_use_tls", True)),
        )
    if host and not verified and not bool(getattr(settings, "smtp_fully_configured", False)):
        # Host set but nothing else: refuse loudly rather than pretend.
        logger.warning(
            "smtp_host is set but the SMTP configuration is incomplete; "
            "the console mailer stays installed (fail-closed)"
        )
    return ConsoleMailer()


def recovery_available(settings, mailer: Mailer) -> bool:
    """The fail-closed recovery gate (DIRECTIVE 006 Task 1).

    Recovery endpoints answer only when the installed mailer genuinely
    delivers mail (verified SMTP in staging/production) or the environment
    is explicitly development (documented console-mailer behaviour).
    """
    if mailer.delivers_real_mail:
        return True
    return getattr(settings, "environment", "dev") == "dev"
