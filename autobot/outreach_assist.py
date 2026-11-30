"""Human-in-the-loop WhatsApp outreach.

Per lead:  system opens the chat (text pre-filled) -> you press Send in WhatsApp (1 key)
           -> you press Enter here -> system marks CONTACTED -> straight to the next chat.

No artificial wait between leads (you already pace it). Set limits.pause_seconds > 0
in config.yaml if you want a delay after each confirmed send.

Nothing is sent by the machine. Respects daily cap, dedup, do_not_contact, re-send guard.
"""
from __future__ import annotations

import sys
import time

from .config import load as load_cfg
from .crm import CRM
from .dashboard import render as render_dashboard
from .message_gen import lint, make_first_message
from .messaging.whatsapp_desktop import WhatsAppDesktopChannel, wa_link


def _prompt(msg: str) -> str:
    try:
        return input(msg).strip().lower()
    except (EOFError, KeyboardInterrupt):
        return "q"


def run(dry: bool = False, limit: int | None = None, auto_yes: bool = False,
        only: list[str] | None = None) -> dict:
    # A real send needs an interactive terminal — you confirm each message with a keypress.
    # Without a TTY, empty stdin must NEVER be read as "yes": refuse (unless --dry).
    if not dry and not auto_yes and not sys.stdin.isatty():
        print("run.py outreach needs an interactive terminal (you press Enter to confirm each send).")
        print("Open a real terminal and run it there, or add --dry to preview without opening chats.")
        return {"error": "no_tty", "opened": 0, "sent": 0}

    cfg = load_cfg()
    crm = CRM()
    ch = WhatsAppDesktopChannel(cfg)
    day_cap = int(cfg.limits.get("max_new_contacts_per_day", 10))
    run_cap = limit or int(cfg.limits.get("max_sends_per_run", 5))
    # assisted outreach is human-paced: no artificial wait. Opt-in via limits.pause_seconds.
    try:
        gap = max(0, int(cfg.limits.get("pause_seconds", 0)))
    except (TypeError, ValueError):
        gap = 0

    only_order = {n.strip().lower(): i for i, n in enumerate(only)} if only else None
    queue = [r for r in crm.by_status("READY_TO_CONTACT")
             if str(r.get("do_not_contact", "")).upper() != "TRUE"
             and (r.get("whatsapp") or r.get("phone"))
             and not r.get("contacted_at")
             and (only_order is None or r["company_name"].strip().lower() in only_order)]
    if only_order:
        queue.sort(key=lambda r: only_order.get(r["company_name"].strip().lower(), 99))
    done = 0
    sent = 0
    report = {"opened": 0, "sent": 0, "skipped": 0, "dnc": 0, "quit": False}

    for r in queue:
        if done >= run_cap:
            print(f"[stop] per-run cap {run_cap} reached")
            break
        # contacted_today() already includes this run's sends (mark_contacted sets contacted_at in memory)
        if crm.contacted_today() >= day_cap:
            print(f"[stop] daily cap {day_cap} reached")
            break

        name = r["company_name"]
        msg = (r.get("first_message") or "").strip()
        try:
            msg = lint(msg) if msg else make_first_message(
                company_name=name, category=r.get("category", ""),
                website_status=r.get("website_status", "none"))
        except ValueError as e:
            print(f"[skip] {name}: bad message ({e})")
            continue
        phone = r.get("whatsapp") or r.get("phone")

        print("\n" + "=" * 64)
        print(f"  {name}   [{r.get('category','')}]   {r.get('website_status','')}")
        print(f"  WhatsApp: +{''.join(c for c in phone if c.isdigit())}")
        print(f"  Reason  : {r.get('reason_for_outreach','')[:110]}")
        print(f"  MESSAGE : {msg}")
        print(f"  link    : {wa_link(phone, msg)}")
        print("=" * 64)

        if dry:
            print("  [dry] chat NOT opened")
            report["opened"] += 1
            done += 1
            continue

        if not auto_yes:
            a = _prompt("  open this chat? [Enter=yes / s=skip / n=do-not-contact / q=quit] ")
            if a in ("s", "skip"):
                report["skipped"] += 1
                continue
            if a in ("n", "no"):
                crm.set_status(name, "DO_NOT_CONTACT", notes=(r.get("notes", "") + " | manual DNC"))
                crm.save()
                report["dnc"] += 1
                continue
            if a not in ("", "y", "yes"):   # q, or anything unexpected -> stop, mark nothing
                report["quit"] = True
                break

        res = ch.send_first_message(r, msg)
        report["opened"] += 1
        if not res.ok:
            print(f"  [error] {res.detail}")
            continue
        print(f"  {res.detail}")
        print("  --> In WhatsApp: review the pre-filled text and press SEND (Enter).")

        c = _prompt("  did you send it? [Enter=yes / n=no, not sent / q=quit] ")
        if c not in ("", "y", "yes"):   # only an explicit yes marks CONTACTED
            if c in ("n", "no"):
                print("  not marked as contacted; stays READY_TO_CONTACT")
                continue
            report["quit"] = True
            break

        crm.mark_contacted(name, msg, "whatsapp_desktop_assisted")
        crm.save()
        sent += 1
        done += 1
        report["sent"] += 1
        print(f"  [CRM] {name} -> CONTACTED")
        if gap and done < run_cap:
            print(f"  (pause {gap}s — from config limits.pause_seconds)")
            time.sleep(gap)
        # gap == 0 (default): straight to the next lead, no artificial wait

    render_dashboard(crm)
    print("\n" + str(report))
    return report


if __name__ == "__main__":
    run(dry="--dry" in sys.argv)
