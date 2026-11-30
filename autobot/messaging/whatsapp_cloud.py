"""WhatsApp Business Cloud API channel.

IMPORTANT — platform policy (WhatsApp Business Policy, Feb 2026):
  Business-initiated messages require prior, explicit opt-in from the recipient
  ("the person gave you their number and confirmed they want to hear from your
  business"). Messaging cold / publicly-listed numbers is prohibited and is the
  leading cause of WABA sending blocks and permanent bans.

Therefore this channel REFUSES cold first-contact. It is usable only for a lead
that has already messaged us (24h customer-service window) or has a recorded
opt-in. `send_first_message` raises PolicyBlockError unless lead['optin'] == 'yes'.
"""
from __future__ import annotations

import re

import requests

from .base import Channel, PolicyBlockError, SendResult

GRAPH = "https://graph.facebook.com"


class WhatsAppCloudChannel(Channel):
    name = "whatsapp"

    def __init__(self, cfg):
        self.cfg = cfg
        self.c = cfg.channel_cfg("whatsapp_cloud")
        self.token = cfg.env.get("WHATSAPP_ACCESS_TOKEN", "")

    def can_cold_contact(self) -> bool:
        return False  # by Meta policy

    def validate_ready(self) -> tuple[bool, str]:
        return self.cfg.whatsapp_ready()

    def _to(self, lead: dict) -> str:
        return re.sub(r"\D", "", lead.get("whatsapp") or lead.get("phone") or "")

    def send_first_message(self, lead: dict, message: str) -> SendResult:
        if str(lead.get("optin", "")).lower() not in ("yes", "true", "1"):
            raise PolicyBlockError(
                "WhatsApp Business Policy forbids business-initiated messages without a recorded "
                "opt-in. This lead has no opt-in; cold first-contact via WhatsApp is not allowed.")
        ok, why = self.validate_ready()
        if not ok:
            return SendResult(False, "whatsapp", detail=why)

        to = self._to(lead)
        url = f"{GRAPH}/{self.c['api_version']}/{self.c['phone_number_id']}/messages"
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "template",
            "template": {
                "name": self.c["template_name"],
                "language": {"code": self.c.get("template_lang", "ru")},
            },
        }
        try:
            r = requests.post(url, headers={"Authorization": f"Bearer {self.token}"},
                              json=payload, timeout=30)
            data = r.json()
        except Exception as e:  # noqa: BLE001
            return SendResult(False, "whatsapp", detail=f"request error: {e}")
        if r.status_code >= 300:
            return SendResult(False, "whatsapp", detail=f"HTTP {r.status_code}: {data}")
        mid = (data.get("messages") or [{}])[0].get("id", "")
        return SendResult(True, "whatsapp", provider_id=mid, detail="template message sent")

    def send_session_reply(self, lead: dict, text: str) -> SendResult:
        """Free-form reply inside the 24h window (after the lead messaged us)."""
        ok, why = self.validate_ready()
        if not ok:
            return SendResult(False, "whatsapp", detail=why)
        url = f"{GRAPH}/{self.c['api_version']}/{self.c['phone_number_id']}/messages"
        payload = {"messaging_product": "whatsapp", "to": self._to(lead),
                   "type": "text", "text": {"body": text}}
        try:
            r = requests.post(url, headers={"Authorization": f"Bearer {self.token}"},
                              json=payload, timeout=30)
            data = r.json()
        except Exception as e:  # noqa: BLE001
            return SendResult(False, "whatsapp", detail=f"request error: {e}")
        if r.status_code >= 300:
            return SendResult(False, "whatsapp", detail=f"HTTP {r.status_code}: {data}")
        return SendResult(True, "whatsapp", provider_id=(data.get("messages") or [{}])[0].get("id", ""))
