"""Draft queue: audits -> personal, scheduled, DRY-RUN drafts. NOTHING in this module sends anything.

Guards at build time: skip anyone already in the CRM (any status), anyone on the opt-out list,
anyone already drafted, businesses without a usable contact; daily cap, send window (Almaty time,
no Sundays) and random gaps between slots; every message carries a built-in opt-out line.
Real sending stays in the existing, separately authorised flows (`run.py outreach` = assisted
WhatsApp where a human presses Send; e-mail channel behind the i_authorize_live_sending kill-switch).
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from . import optout
from .crm import CRM, dedup_keys_for
from .datadir import data_dir
from .message_gen import email_version
from .personal_msg import OPT_OUT, make_personal_message
from .sources_osm import load_harvest

ALMATY = timezone(timedelta(hours=5))      # Kazakhstan is UTC+5 everywhere since 2024-03-01
FREE_MAIL = {"gmail.com", "mail.ru", "yandex.ru", "ya.ru", "bk.ru", "list.ru", "inbox.ru",
             "outlook.com", "hotmail.com", "icloud.com", "yahoo.com", "rambler.ru", "mail.kz"}
MOBILE_RX = re.compile(r"^7(?:70[0-8]|747|75\d|76[0-7]|77\d)\d{7}$")   # 7 + 3-digit mobile code + 7 digits
ELIGIBLE = ("dead", "issues", "social_only")
SITE_STATUS = {"dead": "dead_link", "issues": "outdated", "social_only": "marketplace_only", "none": "none"}
DEFAULTS = {"max_drafts_per_day": 20, "window_start": "10:00", "window_end": "19:00",
            "min_gap_seconds": 90, "max_gap_seconds": 240}


# ---------------------------------------------------------------- helpers
def norm_phone(raw: str) -> str:
    d = re.sub(r"\D", "", raw or "")
    if len(d) == 11 and d[0] in "78":
        d = "7" + d[1:]
    elif len(d) == 10:
        d = "7" + d
    return d if len(d) == 11 and d[0] == "7" else ""


def pick_channel(row: dict) -> tuple[str, str]:
    """Business-domain e-mail first (the only automatable, opt-out friendly channel), else a mobile
    number for ASSISTED WhatsApp (a human presses Send)."""
    email = (row.get("email") or "").strip().lower()
    if "@" in email and email.split("@")[-1] not in FREE_MAIL:
        return "email", email
    wa = norm_phone(row.get("whatsapp", "")) or norm_phone(row.get("phone", ""))
    if wa and MOBILE_RX.match(wa):
        return "whatsapp_assisted", wa
    return "", ""


def _hm(s: str) -> tuple[int, int]:
    h, m = s.split(":")
    return int(h), int(m)


def make_slots(n: int, auto: dict, per_day: Counter, now: datetime) -> list[datetime]:
    cap = int(auto["max_drafts_per_day"])
    (h0, m0), (h1, m1) = _hm(auto["window_start"]), _hm(auto["window_end"])
    lo, hi = int(auto["min_gap_seconds"]), int(auto["max_gap_seconds"])
    rng = random.Random(now.strftime("%Y%m%d%H%M"))
    per_day = Counter(per_day)

    def next_day_start(t: datetime) -> datetime:
        return (t + timedelta(days=1)).replace(hour=h0, minute=m0, second=0, microsecond=0)

    t, slots = now + timedelta(minutes=5), []
    while len(slots) < n:
        if t.weekday() == 6:                         # Sunday: businesses are closed
            t = next_day_start(t)
            continue
        ws, we = t.replace(hour=h0, minute=m0, second=0, microsecond=0), t.replace(hour=h1, minute=m1, second=0, microsecond=0)
        if t < ws:
            t = ws
        if t >= we or per_day[t.date().isoformat()] >= cap:
            t = next_day_start(t)
            continue
        slots.append(t)
        per_day[t.date().isoformat()] += 1
        t += timedelta(seconds=rng.randint(lo, hi))
    return slots


def load_audits(path: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                out[r["key"]] = r["audit"]          # later lines win
    return out


def load_ledger(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def import_csv(path: Path) -> int:
    """Rows resolved by hand (e.g. from 2GIS cards). Columns: name,city,category,website,phone,
    whatsapp,email,instagram,site_kind. site_kind=none means YOU verified there is no site."""
    out_dir = data_dir() / "harvest"
    out_dir.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open(encoding="utf-8-sig", newline="") as f, \
            (out_dir / f"import_{path.stem}.jsonl").open("w", encoding="utf-8") as o:
        for r in csv.DictReader(f):
            name = (r.get("name") or "").strip()
            if not name:
                continue
            site = (r.get("website") or "").strip()
            key = hashlib.sha1(f"{name.lower()}|{site.lower()}|{r.get('phone','')}".encode()).hexdigest()[:12]
            rec = {"key": key, "name": name, "city": r.get("city", ""), "category": r.get("category", ""),
                   "website": site, "phone": r.get("phone", ""), "whatsapp": r.get("whatsapp", ""),
                   "email": r.get("email", ""), "instagram": r.get("instagram", ""),
                   "site_kind": (r.get("site_kind") or "").strip().lower(), "source": f"csv:{path.name}"}
            o.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
    return n


# ---------------------------------------------------------------- build
def build_queue(cfg, *, limit: int | None = None, now: datetime | None = None, log=print) -> dict:
    now = now or datetime.now(ALMATY)
    d = data_dir()
    qdir = d / "queue"
    qdir.mkdir(parents=True, exist_ok=True)
    auto = DEFAULTS | (cfg.raw.get("auto_outreach") or {})
    rows = load_harvest(d / "harvest")
    audits = load_audits(d / "audits.jsonl")
    ledger = load_ledger(qdir / "drafted.jsonl")
    done = {x["id"] for x in ledger}
    per_day = Counter(x["scheduled_at"][:10] for x in ledger)
    seen_contacts = {x["contact"] for x in ledger}
    blocked = optout.load()
    crm = CRM()
    smtp = cfg.channel_cfg("email_smtp")
    email_ready = all(smtp.get(k) for k in ("from_name", "physical_address", "unsubscribe_mailto"))

    skipped: Counter = Counter()
    drafts: list[dict] = []
    for r in rows:
        if limit and len(drafts) >= limit:
            break
        key = r["key"]
        if key in done:
            skipped["already_drafted"] += 1
            continue
        if r.get("website"):
            a = audits.get(key)
            if not a:
                skipped["not_audited_yet"] += 1
                continue
            status = a["status"]
            issues = [i for i in a["issues"] if i.get("message_ok") and i.get("fact")]
            if status not in ELIGIBLE or (status != "social_only" and not issues):
                skipped[f"site_{status}"] += 1
                continue
        elif r.get("site_kind") == "none":
            status, issues, a = "none", [], {}
        else:
            skipped["no_site_unverified"] += 1       # absence of a link in a directory proves nothing
            continue

        channel, contact = pick_channel(r)
        if not channel:
            skipped["no_usable_contact"] += 1
            continue
        if contact in seen_contacts:
            skipped["duplicate_contact"] += 1
            continue
        if optout.is_blocked(phone=r.get("phone", ""), whatsapp=r.get("whatsapp", ""),
                             email=r.get("email", ""), website=r.get("website", ""), blocked=blocked):
            skipped["opted_out"] += 1
            continue
        if crm.find_duplicate(dedup_keys_for(company_name=r["name"], whatsapp=r.get("whatsapp") or r.get("phone", ""),
                                             email=r.get("email", ""), website=r.get("website", ""))):
            skipped["already_in_crm"] += 1
            continue
        try:
            msg = make_personal_message(company=r["name"], website=r.get("website", ""), status=status,
                                        issues=issues, seed=len(drafts) + len(ledger))
        except ValueError as e:
            skipped["message_lint_failed"] += 1
            log(f"lint: {r['name']}: {e}")
            continue

        dr = {"id": key, "company": r["name"], "city": r.get("city", ""), "category": r.get("category", ""),
              "website": r.get("website", ""), "status": status, "channel": channel, "contact": contact,
              "phone": r.get("phone", ""), "whatsapp": r.get("whatsapp", ""), "email": r.get("email", ""),
              "source": r.get("source", ""), "problems": [i["fact"] for i in issues],
              "evidence": [i["evidence"] for i in issues], "message": msg,
              "dry_run": True, "created_at": now.isoformat(timespec="seconds")}
        if channel == "email":
            subject, body = email_version(msg.replace(" " + OPT_OUT, ""), from_name=smtp.get("from_name", "<from_name>"),
                                          physical_address=smtp.get("physical_address", "<address>"),
                                          unsubscribe_mailto=smtp.get("unsubscribe_mailto", "<unsubscribe>"))
            dr.update(email_subject=subject, email_body=body, email_ready=email_ready)
        else:
            dr["wa_link"] = f"https://wa.me/{contact}?text={quote(msg)}"
        seen_contacts.add(contact)
        drafts.append(dr)

    for dr, t in zip(drafts, make_slots(len(drafts), auto, per_day, now)):
        dr["scheduled_at"] = t.isoformat(timespec="seconds")

    stamp = now.strftime("%Y-%m-%d_%H%M")
    if drafts:
        _write_files(qdir, stamp, drafts)
        with (qdir / "drafted.jsonl").open("a", encoding="utf-8") as f:
            for dr in drafts:
                f.write(json.dumps(dr, ensure_ascii=False) + "\n")
    return {"drafted": len(drafts), "skipped": dict(skipped), "file": str(qdir / f"draft_queue_{stamp}.md") if drafts else "",
            "by_channel": dict(Counter(x["channel"] for x in drafts))}


def _write_files(qdir: Path, stamp: str, drafts: list[dict]) -> None:
    cols = ["id", "scheduled_at", "channel", "company", "city", "contact", "website", "status", "problems",
            "message", "wa_link", "email_subject"]
    with (qdir / f"draft_queue_{stamp}.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for dr in drafts:
            w.writerow(dr | {"problems": " | ".join(dr["problems"])})
    lines = [f"# Черновики {stamp} (DRY-RUN, ничего не отправлено)", ""]
    for i, dr in enumerate(drafts, 1):
        lines += [f"## {i}. {dr['company']} ({dr['city']}) — {dr['channel']}",
                  f"- Когда: {dr['scheduled_at']}", f"- Контакт: {dr['contact']}",
                  f"- Сайт: {dr['website'] or '—'} · статус: {dr['status']}"]
        for p, e in zip(dr["problems"], dr["evidence"]):
            lines.append(f"- Проблема: {p} (доказательство: {e})")
        lines += ["", "> " + dr["message"], ""]
    (qdir / f"draft_queue_{stamp}.md").write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------- hand-off to the existing assisted flow
def promote(ids: list[str], *, audit=None) -> dict:
    """Put chosen drafts into the CRM as READY_TO_CONTACT. Run ONLY on the owner's word: the existing
    `run.py outreach` then opens each WhatsApp chat and the owner presses Send.

    Every draft is re-verified against the live site first (`reverify`); whatever the audit cannot
    confirm right now is rejected, never sent."""
    from .reverify import reverify
    from .audit import audit_site
    by_id = {x["id"]: x for x in load_ledger(data_dir() / "queue" / "drafted.jsonl")}
    crm = CRM()
    out = {"promoted": [], "missing": [], "rejected": []}
    for i in ids:
        dr = by_id.get(i)
        if not dr:
            out["missing"].append(i)
            continue
        ok, why = reverify(dr, crm=crm, audit=audit or audit_site)
        if not ok:
            out["rejected"].append(f"{dr['company']}: " + "; ".join(why))
            continue
        wa = dr["contact"] if dr["channel"] == "whatsapp_assisted" else dr["whatsapp"]
        row, why = crm.add_lead(
            company_name=dr["company"], category=dr["category"], city=dr["city"], website=dr["website"],
            website_status=SITE_STATUS.get(dr["status"], ""), whatsapp=wa,
            email=dr["email"], phone=dr["phone"],
            reason_for_outreach="; ".join(dr["problems"]) or "сайта нет (проверено вручную)",
            contact_channel="whatsapp_desktop_assisted" if dr["channel"] != "email" else "email",
            contact_source=dr["source"], source_urls=dr["website"], first_message=dr["message"],
            status="RESEARCHED", notes="auto-draft; evidence: " + " | ".join(dr["evidence"]))
        if not row:
            out["rejected"].append(f"{dr['company']}: {why}")
            continue
        crm.set_status(dr["company"], "QUALIFIED")
        crm.set_status(dr["company"], "READY_TO_CONTACT")
        out["promoted"].append(dr["company"])
    crm.save()
    return out
