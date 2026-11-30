"""Regenerate reports/dashboard.md from the CRM."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from .crm import CRM

ROOT = Path(__file__).resolve().parent.parent


def render(crm: CRM, path: Path | None = None) -> str:
    path = path or ROOT / "reports" / "dashboard.md"
    c = crm.counts()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    hot = crm.by_status("REPLIED", "INTERESTED")
    ready = crm.by_status("READY_TO_CONTACT")
    researched = crm.by_status("RESEARCHED", "QUALIFIED")
    contacted = crm.by_status("CONTACTED")

    def g(k):
        return c.get(k, 0)

    lines = [
        "# DASHBOARD — WEBSITE LEAD HUNTER",
        "",
        f"_Обновлено: {today} (авто)_",
        "",
        "## Totals",
        "```",
        f"NEW              : {g('NEW')}",
        f"RESEARCHED       : {g('RESEARCHED')}   (candidate, needs contact/site check)",
        f"QUALIFIED        : {g('QUALIFIED')}",
        f"REJECTED         : {g('REJECTED')}",
        f"READY_TO_CONTACT : {g('READY_TO_CONTACT')}",
        f"CONTACTED        : {g('CONTACTED')}",
        f"REPLIED          : {g('REPLIED')}",
        f"INTERESTED       : {g('INTERESTED')}",
        f"NOT_INTERESTED   : {g('NOT_INTERESTED')}",
        f"DO_NOT_CONTACT   : {g('DO_NOT_CONTACT')}",
        f"WON              : {g('WON')}",
        f"contacted today  : {crm.contacted_today()}",
        "```",
        "",
        "## HOT LEADS (REPLIED / INTERESTED)",
    ]
    if hot:
        lines.append("| Компания | Категория | Канал | Ответ | Статус |")
        lines.append("|---|---|---|---|---|")
        for r in hot:
            lines.append(f"| {r['company_name']} | {r.get('category','')} | {r.get('contact_channel','')} "
                         f"| {(r.get('response','') or '')[:60]} | {r['status']} |")
    else:
        lines.append("_пусто_")

    lines += ["", "## READY_TO_CONTACT", "| Компания | Категория | Сайт | Канал/контакт | Сообщение |",
              "|---|---|---|---|---|"]
    for r in ready:
        ch = r.get("email") or r.get("whatsapp") or r.get("phone") or ""
        lines.append(f"| {r['company_name']} | {r.get('category','')} | {r.get('website_status','')} "
                     f"| {ch} | {(r.get('first_message','') or '')[:70]} |")

    lines += ["", f"## RESEARCHED — кандидаты, нужен контакт/проверка сайта ({len(researched)})",
              "| Компания | Категория | Сайт | Рейтинг | Нужно |", "|---|---|---|---|---|"]
    for r in researched[:60]:
        need = "contact" if not (r.get("whatsapp") or r.get("email") or r.get("phone")) else ""
        if r.get("website_status") == "unknown":
            need = (need + "+site").strip("+")
        lines.append(f"| {r['company_name']} | {r.get('category','')[:24]} | {r.get('website_status','')} "
                     f"| {r.get('rating','')}/{r.get('review_count','')} | {need} |")

    lines += ["", "## CONTACTED (ожидают ответа)", "| Компания | Когда | Канал |", "|---|---|---|"]
    for r in contacted:
        lines.append(f"| {r['company_name']} | {r.get('contacted_at','')} | {r.get('contact_channel','')} |")

    text = "\n".join(lines) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return text
