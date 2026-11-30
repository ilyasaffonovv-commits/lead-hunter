"""Summary for the owner: what went out, what came back, and ONLY what needs his decision.

Triage of inbound replies (classify.py gives the type):
  needs_owner  - ASKING_PRICE, INTERESTED, ASKING_DETAILS, MAYBE: a person is waiting, owner decides
                 (price and terms are never negotiated by a bot)
  handled      - NOT_INTERESTED / stop words / WRONG_CONTACT: already blocked for good, nothing to do
  ignored      - BOT_REPLY (auto-answers): lead stays CONTACTED
"""
from __future__ import annotations

from collections import Counter

from .crm import CRM

NEEDS_OWNER = ("ASKING_PRICE", "INTERESTED", "ASKING_DETAILS", "MAYBE")
HANDLED = ("NOT_INTERESTED", "WRONG_CONTACT")
LABEL = {"ASKING_PRICE": "спрашивает цену/условия", "INTERESTED": "интерес", "ASKING_DETAILS": "вопрос по услуге",
         "MAYBE": "неясно, нужно решение", "NOT_INTERESTED": "отказ", "WRONG_CONTACT": "не тот контакт",
         "BOT_REPLY": "автоответ"}


def triage(crm: CRM) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {"needs_owner": [], "handled": [], "ignored": []}
    for r in crm.rows:
        rt = r.get("response_type", "")
        if not rt or r.get("status") in ("WON", "CLOSED_NO_RESPONSE"):
            continue
        if rt in NEEDS_OWNER and r.get("status") in ("REPLIED", "INTERESTED"):
            out["needs_owner"].append(r)
        elif rt in HANDLED or r.get("do_not_contact") == "TRUE":
            out["handled"].append(r)
        elif rt == "BOT_REPLY":
            out["ignored"].append(r)
    return out


def render(crm: CRM) -> str:
    t = triage(crm)
    c = Counter(r.get("status", "") for r in crm.rows)
    lines = [f"Всего в CRM: {len(crm.rows)} | отправлено (CONTACTED+): "
             f"{sum(v for k, v in c.items() if k in ('CONTACTED', 'REPLIED', 'INTERESTED', 'NOT_INTERESTED', 'WON', 'CLOSED_NO_RESPONSE'))}"
             f" | сегодня: {crm.contacted_today()}",
             f"Ответы: ждут решения Ильи — {len(t['needs_owner'])}, закрыто само — {len(t['handled'])}, "
             f"автоответов — {len(t['ignored'])}", ""]
    if t["needs_owner"]:
        lines.append("ТРЕБУЕТ ИЛЬЮ:")
        for r in t["needs_owner"]:
            lines.append(f"- {r['company_name']} ({LABEL.get(r['response_type'], r['response_type'])}), "
                         f"WhatsApp {r.get('whatsapp') or '—'}: «{(r.get('response') or '')[:200]}»")
    else:
        lines.append("Решений от Ильи сейчас никто не ждёт.")
    return "\n".join(lines)
