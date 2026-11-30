from __future__ import annotations

from dataclasses import dataclass


class PolicyBlockError(RuntimeError):
    """Raised when a send would violate a platform policy (e.g. WhatsApp cold outreach)."""


@dataclass
class SendResult:
    ok: bool
    channel: str
    provider_id: str = ""
    detail: str = ""
    simulated: bool = False


class Channel:
    name = "base"

    def can_cold_contact(self) -> bool:
        return False

    def validate_ready(self) -> tuple[bool, str]:
        return False, "not implemented"

    def send_first_message(self, lead: dict, message: str) -> SendResult:
        raise NotImplementedError
