"""Local CRM: leads.csv (one row per company) + history.jsonl (event log).

Keeps the file human-readable and hand-editable. All writes go through here so
dedup, the state machine and history stay consistent.
"""
from __future__ import annotations

import csv
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from . import optout

ROOT =Path(__file__).resolve().parent.parent
LEADS_CSV = ROOT / "leads" / "leads.csv"
HISTORY = ROOT / "leads" / "history.jsonl"

FIELDS = [
    "company_name", "category", "city", "website", "website_status", "reason_for_outreach",
    "whatsapp", "email", "phone", "contact_channel", "contact_source", "source_urls",
    "rating", "review_count", "status", "contacted_at", "first_message", "response",
    "response_type", "do_not_contact", "dedup_keys", "notes",
]

# state machine: from -> allowed next
STATES = {
    "NEW": {"RESEARCHED", "DO_NOT_CONTACT"},
    "RESEARCHED": {"QUALIFIED", "REJECTED", "DO_NOT_CONTACT"},
    "QUALIFIED": {"READY_TO_CONTACT", "DO_NOT_CONTACT"},
    "READY_TO_CONTACT": {"CONTACTED", "DO_NOT_CONTACT"},
    "CONTACTED": {"REPLIED", "CLOSED_NO_RESPONSE", "DO_NOT_CONTACT"},
    "REPLIED": {"INTERESTED", "NOT_INTERESTED", "CONTACTED", "DO_NOT_CONTACT", "WON"},
    "INTERESTED": {"WON", "NOT_INTERESTED", "DO_NOT_CONTACT"},
    "NOT_INTERESTED": {"DO_NOT_CONTACT"},
    "CLOSED_NO_RESPONSE": {"REPLIED", "DO_NOT_CONTACT"},
    "REJECTED": set(),
    "DO_NOT_CONTACT": set(),
    "WON": set(),
}

_STOPWORDS = {"ип", "тоо", "оао", "ао", "kz", "almaty", "алматы", "company", "студия", "цех"}
DK_SEP = " | "  # dedup_keys separator (name: keys contain spaces, so can't split on space)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def _norm_name(s: str) -> str:
    s = (s or "").lower().strip()
    s = re.sub(r"[^a-zа-яё0-9 ]", "", s)
    toks = [t for t in s.split() if t and t not in _STOPWORDS]
    return " ".join(toks)


def _domain(url: str) -> str:
    m = re.search(r"https?://([^/?#]+)", url or "")
    host = (m.group(1) if m else "").lower().split("@")[-1].split(":")[0]
    # NB: str.lstrip("www.") strips a *character set* and mangles hosts like "web-studio.kz"
    return re.sub(r"^www\d?\.", "", host)


def dedup_keys_for(*, company_name="", whatsapp="", email="", website="", source_urls="") -> set[str]:
    keys: set[str] = set()
    n = _norm_name(company_name)
    if n:
        keys.add("name:" + n)
    # phone keys ONLY from the whatsapp/phone value, never from source_urls (firm ids live there)
    for num in re.findall(r"\d{10,15}", whatsapp or ""):
        keys.add("wa:" + num[-10:])
    if email:
        keys.add("email:" + email.lower().strip())
    d = _domain(website)
    if d and "2gis" not in d and "satu.kz" not in d:
        keys.add("site:" + d)
    for ig in re.findall(r"instagram\.com/([A-Za-z0-9_.]+)", source_urls or ""):
        keys.add("ig:" + ig.lower())
    for fid in re.findall(r"2gis\.[a-z]+/[a-z]+/firm/(\d+)", source_urls or ""):
        keys.add("2gis:" + fid)
    return keys


class CRM:
    def __init__(self, path: Path = LEADS_CSV, history: Path = HISTORY):
        self.path = Path(path)
        self.history = Path(history)
        self.rows: list[dict] = []
        self._load()

    # ---------- io ----------
    def _load(self) -> None:
        self.rows = []
        if not self.path.exists():
            return
        with self.path.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                self.rows.append({k: (r.get(k, "") or "") for k in FIELDS})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for r in self.rows:
            if not r.get("dedup_keys"):
                r["dedup_keys"] = DK_SEP.join(sorted(dedup_keys_for(
                    company_name=r.get("company_name", ""), whatsapp=r.get("whatsapp", ""),
                    email=r.get("email", ""), website=r.get("website", ""),
                    source_urls=r.get("source_urls", ""))))
        tmp = self.path.with_suffix(".csv.tmp")
        with tmp.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
            w.writeheader()
            w.writerows(self.rows)
        tmp.replace(self.path)

    def log(self, event: str, **data) -> None:
        self.history.parent.mkdir(parents=True, exist_ok=True)
        rec = {"ts": now_iso(), "event": event, **data}
        with self.history.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # ---------- dedup ----------
    def _row_keys(self, r: dict) -> set[str]:
        raw = r.get("dedup_keys", "") or ""
        if DK_SEP in raw:
            parts = raw.split(DK_SEP)
        else:
            parts = [raw]  # legacy single/space-joined — recompute instead
        parts = [p.strip() for p in parts if p.strip()]
        fresh = dedup_keys_for(
            company_name=r.get("company_name", ""), whatsapp=r.get("whatsapp", ""),
            email=r.get("email", ""), website=r.get("website", ""),
            source_urls=r.get("source_urls", ""))
        if not parts or any(" " in p and not p.startswith("name:") for p in parts):
            return set(fresh)
        # stored keys may carry the old mangled "site:" form (see _domain) -> also match the fixed one
        return set(parts) | {k for k in fresh if k.startswith("site:")}

    def _all_keys(self) -> dict[str, dict]:
        idx: dict[str, dict] = {}
        for r in self.rows:
            for k in self._row_keys(r):
                idx[k] = r
        return idx

    def find_duplicate(self, keys: Iterable[str]) -> dict | None:
        idx = self._all_keys()
        for k in keys:
            if k in idx:
                return idx[k]
        return None

    def get(self, company_name: str) -> dict | None:
        target = _norm_name(company_name)
        for r in self.rows:
            if _norm_name(r["company_name"]) == target:
                return r
        # fall back to any dedup-key hit
        return self.find_duplicate(dedup_keys_for(company_name=company_name))

    # ---------- mutations ----------
    def add_lead(self, **fields) -> tuple[dict | None, str]:
        keys = dedup_keys_for(
            company_name=fields.get("company_name", ""), whatsapp=fields.get("whatsapp", ""),
            email=fields.get("email", ""), website=fields.get("website", ""),
            source_urls=fields.get("source_urls", ""))
        dup = self.find_duplicate(keys)
        if dup:
            return None, f"duplicate of '{dup['company_name']}' ({dup['status']})"
        row = {k: "" for k in FIELDS}
        row.update({k: str(v) for k, v in fields.items() if k in FIELDS})
        row.setdefault("status", "NEW")
        if not row.get("status"):
            row["status"] = "NEW"
        row["do_not_contact"] = str(fields.get("do_not_contact", "FALSE")).upper()
        row["dedup_keys"] = DK_SEP.join(sorted(keys))
        self.rows.append(row)
        self.log("lead_added", company=row["company_name"], category=row.get("category", ""),
                 status=row["status"], website_status=row.get("website_status", ""))
        return row, "added"

    def set_status(self, company_name: str, new_status: str, **extra) -> bool:
        r = self.get(company_name)
        if not r:
            return False
        cur = r.get("status", "NEW") or "NEW"
        if new_status != cur and new_status not in STATES.get(cur, set()) and cur not in ("NEW", ""):
            self.log("status_change_forced", company=r["company_name"], frm=cur, to=new_status)
        r["status"] = new_status
        for k, v in extra.items():
            if k in FIELDS:
                r[k] = str(v)
        if new_status == "DO_NOT_CONTACT":
            r["do_not_contact"] = "TRUE"
        self.log("status_change", company=r["company_name"], frm=cur, to=new_status)
        return True

    def mark_contacted(self, company_name: str, message: str, channel: str, provider_id: str = "") -> bool:
        r = self.get(company_name)
        if not r:
            return False
        r["status"] = "CONTACTED"
        r["contacted_at"] = now_iso()
        r["first_message"] = message
        r["contact_channel"] = channel
        self.log("first_message_sent", company=r["company_name"], channel=channel,
                 provider_id=provider_id, message=message)
        return True

    def record_reply(self, company_name: str, text: str, response_type: str) -> bool:
        r = self.get(company_name)
        if not r:
            return False
        r["response"] = text
        r["response_type"] = response_type
        nxt = {
            "INTERESTED": "INTERESTED", "MAYBE": "REPLIED", "ASKING_PRICE": "REPLIED",
            "ASKING_DETAILS": "REPLIED", "NOT_INTERESTED": "NOT_INTERESTED",
            "BOT_REPLY": "CONTACTED", "WRONG_CONTACT": "DO_NOT_CONTACT",
        }.get(response_type, "REPLIED")
        if optout.wants_stop(text):          # "не пишите / стоп / отпишите": never contact again
            nxt = "DO_NOT_CONTACT"
        r["status"] = nxt
        if nxt in ("NOT_INTERESTED", "DO_NOT_CONTACT"):
            r["do_not_contact"] = "TRUE"
            try:                              # also block them in every future auto-draft run
                optout.add(r.get("whatsapp", ""), r.get("phone", ""), r.get("email", ""), r.get("website", ""))
            except OSError:
                pass
        self._append_transcript(r, [("КЛИЕНТ", text)], header=f"reply ({response_type})")
        self.log("reply_recorded", company=r["company_name"], response_type=response_type, text=text)
        return True

    def _append_transcript(self, row: dict, turns: list[tuple[str, str]], header: str = "") -> None:
        conv_dir = self.path.parent / "conversations"
        conv_dir.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", _norm_name(row["company_name"])).strip("-") or "lead"
        p = conv_dir / f"{slug}.md"
        new = not p.exists()
        with p.open("a", encoding="utf-8") as f:
            if new:
                f.write(f"# {row['company_name']}\n\n"
                        f"- WhatsApp: {row.get('whatsapp','')}\n"
                        f"- Первое сообщение: {row.get('first_message','')}\n"
                        f"- contacted_at: {row.get('contacted_at','')}\n")
            f.write(f"\n## {now_iso()} — {header}\n")
            for who, msg in turns:
                f.write(f"- **{who}**: {msg}\n")

    # ---------- queries ----------
    def by_status(self, *statuses: str) -> list[dict]:
        s = set(statuses)
        return [r for r in self.rows if r.get("status", "") in s]

    def contacted_today(self) -> int:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return sum(1 for r in self.rows if (r.get("contacted_at", "") or "").startswith(today))

    def counts(self) -> dict[str, int]:
        c: dict[str, int] = {}
        for r in self.rows:
            c[r.get("status", "?")] = c.get(r.get("status", "?"), 0) + 1
        return c
