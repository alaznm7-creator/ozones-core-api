"""EmailProvider abstraction with MockEmailProvider and non-blocking SMTP adapter."""

import asyncio
import smtplib
from abc import ABC, abstractmethod
from dataclasses import dataclass
from email.message import EmailMessage


@dataclass(frozen=True)
class EmailResult:
    provider: str
    status: str  # sent|queued|mocked|failed
    message_id: str | None = None
    error: str | None = None


class EmailProvider(ABC):
    name: str

    @abstractmethod
    async def send_email(self, recipient: str, subject: str, body_text: str) -> EmailResult: ...


class MockEmailProvider(EmailProvider):
    name = "mock"

    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []

    async def send_email(self, recipient: str, subject: str, body_text: str) -> EmailResult:
        self.sent.append({"recipient": recipient, "subject": subject, "body": body_text})
        return EmailResult(provider=self.name, status="mocked", message_id=f"mock-{len(self.sent)}")


class SMTPEmailProvider(EmailProvider):
    name = "smtp"

    def __init__(
        self,
        host: str,
        port: int,
        from_address: str,
        from_name: str = "Ozones Core",
        username: str | None = None,
        password: str | None = None,
        use_tls: bool = True,
    ) -> None:
        self.host = host
        self.port = port
        self.from_address = from_address
        self.from_name = from_name
        self.username = username
        self.password = password
        self.use_tls = use_tls

    def _send_sync(self, recipient: str, subject: str, body_text: str) -> None:
        msg = EmailMessage()
        msg["From"] = f"{self.from_name} <{self.from_address}>"
        msg["To"] = recipient
        msg["Subject"] = subject
        msg.set_content(body_text)
        with smtplib.SMTP(self.host, self.port, timeout=10) as client:
            if self.use_tls:
                client.starttls()
            if self.username and self.password:
                client.login(self.username, self.password)
            client.send_message(msg)

    async def send_email(self, recipient: str, subject: str, body_text: str) -> EmailResult:
        try:
            await asyncio.to_thread(self._send_sync, recipient, subject, body_text)
            return EmailResult(provider=self.name, status="sent")
        except Exception as exc:
            return EmailResult(provider=self.name, status="failed", error=str(exc))
