from __future__ import annotations

from .base import Channel, SendResult


class DryRunChannel(Channel):
    name = "dry_run"

    def __init__(self, reason: str = ""):
        self.reason = reason

    def can_cold_contact(self) -> bool:
        return True  # simulation only

    def validate_ready(self) -> tuple[bool, str]:
        return True, f"dry-run ({self.reason})"

    def send_first_message(self, lead: dict, message: str) -> SendResult:
        target = lead.get("email") or lead.get("whatsapp") or lead.get("phone") or "?"
        return SendResult(ok=True, channel="dry_run", simulated=True,
                          detail=f"SIMULATED -> {lead.get('company_name')} <{target}>: {message}")
