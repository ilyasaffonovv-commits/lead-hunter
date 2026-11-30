"""Day batch for the phone: one self-contained HTML page, a tap-card per company.

Tap the green button -> WhatsApp opens with the ready text -> the owner presses Send himself.
Nothing is sent from here; no tokens or secrets are used. Only autopilot leads (notes start with
"auto-draft") in READY_TO_CONTACT, capped by limits.max_new_contacts_per_day.
"""
from __future__ import annotations

import html
import re
from datetime import datetime
from urllib.parse import quote

from .crm import CRM


def build(cfg, out_path, crm: CRM | None = None) -> int:
    crm = crm or CRM()
    cap = int(cfg.limits.get("max_new_contacts_per_day", 15))
    rows = [r for r in crm.by_status("READY_TO_CONTACT")
            if (r.get("notes") or "").startswith("auto-draft") and re.sub(r"\D", "", r.get("whatsapp", ""))]
    rows = rows[:max(0, cap - crm.contacted_today())]
    cards = []
    for i, r in enumerate(rows, 1):
        num = re.sub(r"\D", "", r["whatsapp"])
        link = f"https://wa.me/{num}?text={quote(r['first_message'])}"
        facts = html.escape(r.get("reason_for_outreach", "") or "—")
        ev = html.escape((r.get("notes") or "").replace("auto-draft; evidence: ", ""))
        cards.append(
            f"<section><h2>{i}. {html.escape(r['company_name'])}</h2>"
            f"<p class=m>{html.escape(r.get('city',''))} · {html.escape(r.get('category',''))}</p>"
            f"<p><b>Проверено:</b> {facts}</p><p class=m>Доказательство: {ev}</p>"
            f"<blockquote>{html.escape(r['first_message'])}</blockquote>"
            f"<a class=go href=\"{html.escape(link)}\">Открыть WhatsApp</a>"
            f"<p class=m>После отправки напиши Хантеру: «отправил {html.escape(r['company_name'])}»</p></section>")
    page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>Партия на сегодня</title><style>body{font:16px system-ui;margin:12px;background:#f4f4f4}"
            "section{background:#fff;border-radius:12px;padding:12px;margin:0 0 12px}h2{margin:0 0 4px;font-size:18px}"
            ".m{color:#666;font-size:13px}blockquote{margin:8px 0;padding:8px;background:#eef;border-radius:8px}"
            ".go{display:block;text-align:center;background:#25d366;color:#fff;padding:14px;border-radius:10px;"
            "text-decoration:none;font-weight:600}</style>"
            f"<h1>Партия на {datetime.now().strftime('%d.%m')}: {len(cards)} шт.</h1>"
            "<p class=m>Ничего не отправлено. Send жмёшь ты. Проверенные факты указаны в каждой карточке.</p>"
            + ("".join(cards) or "<p>На сегодня готовых нет.</p>"))
    out_path.write_text(page, encoding="utf-8")
    return len(cards)
