"""WhatsApp Desktop / Web assisted channel.

Legal boundary (see docs/WHATSAPP_AUDIT.md):
  * We open the chat with the agreed text PRE-FILLED via the official click-to-chat
    link (`https://wa.me/<phone>?text=...`). WhatsApp Desktop handles it.
  * We DO NOT press Send. We DO NOT automate the WhatsApp window or WhatsApp Web.
  * The human presses one key to send. Nothing here evades that.

So `send_first_message` returns ok with `pending_confirm=True` and never `simulated`
unless dry-run. The outreach-assist queue is what marks CONTACTED after the human confirms.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import urllib.parse

from .base import Channel, SendResult


def wa_link(phone_digits: str, text: str) -> str:
    p = re.sub(r"\D", "", phone_digits)
    return f"https://wa.me/{p}?text=" + urllib.parse.quote(text)


def wa_native(phone_digits: str, text: str) -> str:
    p = re.sub(r"\D", "", phone_digits)
    return f"whatsapp://send?phone={p}&text=" + urllib.parse.quote(text)


def open_chat(phone_digits: str, text: str, prefer_native: bool = True) -> tuple[bool, str]:
    """Open WhatsApp Desktop on this chat with `text` pre-filled in the compose box.

    Does NOT press Send. Tries the native whatsapp:// protocol first (goes straight to
    WhatsApp Desktop), then the wa.me web link as a fallback.
    """
    system = platform.system()
    web, native = wa_link(phone_digits, text), wa_native(phone_digits, text)
    # wa.me (https) is proven reliable on this machine; native whatsapp:// as secondary.
    # 2026-10-15: owner wants the installed WhatsApp Desktop, not WhatsApp Web in a browser,
    # so whatsapp:// goes first on every OS; the wa.me link (browser handoff) is only the fallback.
    urls = [native, web] if prefer_native else [web, native]
    last = ""
    for url in urls:
        try:
            if system == "Windows":
                os.startfile(url)  # ShellExecute directly; no cmd.exe '&' mangling
            elif system == "Darwin":
                subprocess.run(["open", url], check=True, timeout=15)
            else:
                opener = shutil.which("xdg-open")
                if not opener:
                    return False, "no xdg-open"
                subprocess.run([opener, url], check=True, timeout=15)
            return True, url
        except Exception as e:  # noqa: BLE001
            last = f"failed to open ({url.split('?')[0]}): {e}"
    return False, last


class WhatsAppDesktopChannel(Channel):
    name = "whatsapp_desktop"

    def __init__(self, cfg=None):
        self.cfg = cfg

    def can_cold_contact(self) -> bool:
        # assisted: allowed, because a human performs the actual send
        return True

    def validate_ready(self) -> tuple[bool, str]:
        if platform.system() != "Windows":
            return True, "non-Windows: will use default URL handler"
        return True, "WhatsApp Desktop click-to-chat"

    def send_first_message(self, lead: dict, message: str) -> SendResult:
        phone = lead.get("whatsapp") or lead.get("phone") or ""
        if not re.search(r"\d{9,}", phone):
            return SendResult(False, self.name, detail="no usable WhatsApp number")
        ok, info = open_chat(phone, message)
        if not ok:
            return SendResult(False, self.name, detail=info)
        # chat opened with text pre-filled; human must press Send.
        return SendResult(True, self.name, provider_id="", simulated=False,
                          detail=f"CHAT_OPENED (pre-filled, awaiting manual send): {info}")
