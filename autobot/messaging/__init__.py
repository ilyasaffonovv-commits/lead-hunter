from __future__ import annotations

from .base import Channel, SendResult, PolicyBlockError
from .dry_run import DryRunChannel
from .email_smtp import EmailChannel
from .whatsapp_cloud import WhatsAppCloudChannel


def build_channel(name: str, cfg, *, live: bool) -> Channel:
    name = (name or "none").lower()
    if not live or name == "dry_run" or name == "none":
        return DryRunChannel(reason=f"mode!=live or channel={name}")
    if name == "email":
        return EmailChannel(cfg)
    if name == "whatsapp":
        return WhatsAppCloudChannel(cfg)
    return DryRunChannel(reason=f"unknown channel {name}")
