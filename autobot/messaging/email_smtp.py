"""Official SMTP email channel — the only compliant automated cold first-contact path.

Compliance guardrails (you are still responsible for local law):
  * real From name + verifiable postal address in every message
  * one-line, no-cost opt-out
  * plain text, no tracking pixels, no attachments
  * only sent to a *business* address published by the business itself
"""
from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage

from ..message_gen import email_version
from .base import Channel, SendResult

_PERSONAL = ("gmail.com", "mail.ru", "yandex.", "bk.ru", "inbox.ru", "list.ru", "icloud.com",
             "outlook.com", "hotmail.com")


class EmailChannel(Channel):
    name = "email"

    def __init__(self, cfg):
        self.cfg = cfg
        self.c = cfg.channel_cfg("email_smtp")
        self.user = cfg.env.get("SMTP_USER", "")
        self.password = cfg.env.get("SMTP_PASS", "")

    def can_cold_contact(self) -> bool:
        return True

    def validate_ready(self) -> tuple[bool, str]:
        return self.cfg.email_ready()

    def _is_business_email(self, addr: str) -> bool:
        dom = addr.split("@")[-1].lower()
        return bool(addr) and "@" in addr and dom not in _PERSONAL

    def send_first_message(self, lead: dict, message: str) -> SendResult:
        to = (lead.get("email") or "").strip()
        if not to:
            return SendResult(False, "email", detail="no email address for this lead")
        if self.c and self.cfg.raw.get("first_contact", {}).get("require_business_email", True) \
                and not self._is_business_email(to):
            return SendResult(False, "email", detail=f"{to} looks personal, not a business address")

        ok, why = self.validate_ready()
        if not ok:
            return SendResult(False, "email", detail=why)

        subject, body = email_version(
            message, from_name=self.c["from_name"],
            physical_address=self.c["physical_address"],
            unsubscribe_mailto=self.c.get("unsubscribe_mailto", self.c["from_email"]))

        msg = EmailMessage()
        msg["From"] = f'{self.c["from_name"]} <{self.c["from_email"]}>'
        msg["To"] = to
        if self.c.get("reply_to"):
            msg["Reply-To"] = self.c["reply_to"]
        msg["Subject"] = subject
        unsub = self.c.get("unsubscribe_mailto") or self.c["from_email"]
        msg["List-Unsubscribe"] = f"<mailto:{unsub}?subject=STOP>"
        msg.set_content(body)

        try:
            ctx = ssl.create_default_context()
            with smtplib.SMTP(self.c["host"], int(self.c.get("port", 587)), timeout=30) as s:
                if self.c.get("use_tls", True):
                    s.starttls(context=ctx)
                s.login(self.user, self.password)
                s.send_message(msg)
        except Exception as e:  # noqa: BLE001
            return SendResult(False, "email", detail=f"SMTP error: {e}")
        return SendResult(True, "email", provider_id=to, detail=f"email sent to {to}")
