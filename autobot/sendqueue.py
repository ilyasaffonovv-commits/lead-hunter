"""Send queue: takes READY_TO_CONTACT leads and sends the first message under hard guards."""
from __future__ import annotations

import time
from dataclasses import dataclass

from .crm import CRM
from .message_gen import lint, make_first_message
from .messaging.base import Channel, PolicyBlockError


@dataclass
class QueueReport:
    attempted: int = 0
    sent: int = 0
    simulated: int = 0
    skipped: int = 0
    blocked: int = 0
    errors: int = 0
    lines: list[str] | None = None

    def __post_init__(self):
        self.lines = self.lines or []


def _contact_value(lead: dict, channel_name: str) -> str:
    if channel_name in ("email",):
        return lead.get("email", "")
    if channel_name in ("whatsapp", "dry_run"):
        return lead.get("whatsapp") or lead.get("phone") or lead.get("email", "")
    return ""


def run_queue(crm: CRM, channel: Channel, cfg) -> QueueReport:
    rep = QueueReport()
    limits = cfg.limits
    day_cap = int(limits.get("max_new_contacts_per_day", 10))
    run_cap = int(limits.get("max_sends_per_run", 5))
    gap = int(limits.get("min_seconds_between_sends", 90))
    channel_name = getattr(channel, "name", "dry_run")

    ready = crm.by_status("READY_TO_CONTACT")
    for lead in ready:
        if rep.sent + rep.simulated >= run_cap:
            rep.lines.append(f"stop: per-run cap {run_cap} reached")
            break
        if crm.contacted_today() + rep.sent >= day_cap:
            rep.lines.append(f"stop: daily cap {day_cap} reached")
            break

        name = lead["company_name"]
        if str(lead.get("do_not_contact", "")).upper() == "TRUE":
            rep.skipped += 1
            rep.lines.append(f"skip {name}: do_not_contact")
            continue
        if lead.get("contacted_at"):
            rep.skipped += 1
            rep.lines.append(f"skip {name}: already contacted {lead['contacted_at']}")
            continue

        cv = _contact_value(lead, channel_name)
        if not cv:
            rep.skipped += 1
            rep.lines.append(f"skip {name}: no contact value for channel '{channel_name}'")
            continue

        # message: reuse stored first_message if present & valid, else generate
        msg = lead.get("first_message", "").strip()
        try:
            msg = lint(msg) if msg else make_first_message(
                company_name=name, category=lead.get("category", ""),
                website_status=lead.get("website_status", "none"))
        except ValueError as e:
            rep.errors += 1
            rep.lines.append(f"error {name}: bad message ({e})")
            continue

        rep.attempted += 1
        try:
            res = channel.send_first_message(lead, msg)
        except PolicyBlockError as e:
            rep.blocked += 1
            crm.log("send_blocked", company=name, channel=channel_name, reason=str(e))
            rep.lines.append(f"BLOCKED {name}: {e}")
            continue
        except Exception as e:  # noqa: BLE001
            rep.errors += 1
            rep.lines.append(f"error {name}: {e}")
            continue

        if not res.ok:
            rep.errors += 1
            rep.lines.append(f"fail {name}: {res.detail}")
            continue

        if res.simulated:
            rep.simulated += 1
            crm.log("first_message_simulated", company=name, channel=channel_name, message=msg)
            crm.get(name)["first_message"] = msg
            rep.lines.append(f"SIMULATED {name}: {msg}")
        else:
            rep.sent += 1
            crm.mark_contacted(name, msg, channel_name, res.provider_id)
            rep.lines.append(f"SENT {name} via {channel_name}: {msg}")
            crm.save()
            if gap and (rep.sent < run_cap):
                time.sleep(gap)

    crm.save()
    return rep
