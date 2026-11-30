"""Fresh re-verification of a draft right before it is handed to sending.

A draft is only as good as the audit it came from, and sites change (or go down for an hour).
`reverify()` re-runs the audit now and lets a draft through only if everything the message claims
is confirmed again. Anything unconfirmed -> reject (the message is NOT sent, not "softened").
"""
from __future__ import annotations

import re

from . import optout
from .audit import audit_site
from .crm import CRM, dedup_keys_for


def _norm(fact: str) -> str:
    """Compare facts without numbers that legitimately wobble ("около 5 секунд") and without the
    broken-link suffix (the button text stays, the probed URL may differ)."""
    f = re.sub(r"\d+", "#", (fact or "").lower())
    return f.split(" ведёт на несуществующую")[0] + (" ведёт на несуществующую" if "ведёт на несуществующую" in f else "")


def reverify(dr: dict, *, crm: CRM | None = None, audit=audit_site) -> tuple[bool, list[str]]:
    """-> (ok, reasons). reasons is empty when ok."""
    why: list[str] = []
    if optout.is_blocked(phone=dr.get("phone", ""), whatsapp=dr.get("whatsapp", ""),
                         email=dr.get("email", ""), website=dr.get("website", "")):
        why.append("в списке отказов")
    crm = crm or CRM()
    if crm.find_duplicate(dedup_keys_for(company_name=dr["company"], whatsapp=dr.get("whatsapp") or dr.get("phone", ""),
                                         email=dr.get("email", ""), website=dr.get("website", ""))):
        why.append("уже есть в CRM")

    status = dr.get("status")
    if status == "none":
        # "сайта нет" нельзя перепроверить автоматически: это утверждение владельца (CSV, site_kind=none)
        if not str(dr.get("source", "")).startswith("csv:"):
            why.append("«сайта нет» без ручной проверки")
    elif not dr.get("website"):
        why.append("нет адреса сайта для перепроверки")
    else:
        fresh = audit(dr["website"])
        if fresh.status != status:
            why.append(f"статус сайта изменился: было {status}, сейчас {fresh.status}")
        else:
            have = {_norm(i.fact) for i in fresh.message_issues()}
            for p in dr.get("problems", []):
                if _norm(p) not in have:
                    why.append(f"не подтвердилось: «{p}»")
    return (not why), why
