"""Anti-duplicate ledger for outbound WhatsApp (and later Telegram) first messages.

One sqlite file (data dir, i.e. D: when mounted). Rule: a person/company is written to ONCE, ever.
Every identity is stored as a normalised key (phone:XXXXXXXXXX, name:..., tg:..., site:...) and `claim()`
refuses a row if ANY of its keys is already known, whatever the source (CRM, drafts, WhatsApp, Telegram).

Nothing here sends anything.
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import optout
from .crm import LEADS_CSV, _norm_name
from .datadir import FALLBACK, data_dir

ALMATY = timezone(timedelta(hours=5))

# queued -> sending -> sent -> replied | (failed | no_whatsapp | optout | skipped)
STATUSES = ("queued", "sending", "sent", "replied", "failed", "no_whatsapp", "optout", "skipped")
STATUS_RU = {"queued": "в очереди", "sending": "отправляется", "sent": "отправлено", "replied": "ответил",
             "failed": "ошибка", "no_whatsapp": "нет WhatsApp", "optout": "не писать", "skipped": "пропущен"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS outreach (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company TEXT NOT NULL,
    phone TEXT,                     -- 11 digits, 7XXXXXXXXXX
    channel TEXT NOT NULL DEFAULT 'whatsapp',
    source TEXT NOT NULL DEFAULT '',   -- crm / draft:<id> / import:... / tg:...
    site_status TEXT DEFAULT '',
    analysis TEXT DEFAULT '',          -- short human-readable analysis of the site situation
    variant TEXT DEFAULT '',
    text TEXT DEFAULT '',
    status TEXT NOT NULL,
    planned_for TEXT DEFAULT '',
    sent_at TEXT DEFAULT '',
    reply_text TEXT DEFAULT '',
    reply_type TEXT DEFAULT '',
    reply_at TEXT DEFAULT '',
    notified INTEGER DEFAULT 0,
    error TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS keys (
    key TEXT PRIMARY KEY,
    outreach_id INTEGER NOT NULL REFERENCES outreach(id)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    outreach_id INTEGER,
    event TEXT NOT NULL,
    detail TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS state (k TEXT PRIMARY KEY, v TEXT);
CREATE INDEX IF NOT EXISTS ix_outreach_status ON outreach(status);
"""


def now_iso() -> str:
    return datetime.now(ALMATY).isoformat(timespec="seconds")


def norm_phone(raw: str) -> str:
    d = re.sub(r"\D", "", raw or "")
    if len(d) == 11 and d[0] in "78":
        d = "7" + d[1:]
    elif len(d) == 10:
        d = "7" + d
    return d if len(d) == 11 and d[0] == "7" else ""


def keys_for(*, company: str = "", phone: str = "", tg: str = "", website: str = "", email: str = "") -> set[str]:
    """All identity keys of one outreach target. Phone is compared by its last 10 digits."""
    ks: set[str] = set()
    p = norm_phone(phone)
    if p:
        ks.add("phone:" + p[-10:])
    if tg:
        ks.add("tg:" + tg.lstrip("@").lower())
    n = _norm_name(company)
    if n:
        ks.add("name:" + n)
    if email:
        ks.add("email:" + email.lower().strip())
    # NB: website domains are deliberately NOT keys: many firms list instagram.com / a shared marketplace as "site"
    return ks


def default_path() -> Path:
    return data_dir() / "wa_outbound.sqlite3"


class WaDB:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.path)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(SCHEMA)
        self.con.commit()

    def close(self) -> None:
        self.con.close()

    # ---------------------------------------------------------------- basics
    def event(self, outreach_id: int | None, event: str, detail: str = "") -> None:
        self.con.execute("INSERT INTO events(ts, outreach_id, event, detail) VALUES (?,?,?,?)",
                         (now_iso(), outreach_id, event, detail[:500]))
        self.con.commit()

    def known(self, keys: set[str]) -> sqlite3.Row | None:
        if not keys:
            return None
        q = ",".join("?" * len(keys))
        return self.con.execute(
            f"SELECT o.* FROM keys k JOIN outreach o ON o.id=k.outreach_id WHERE k.key IN ({q}) LIMIT 1",
            tuple(keys)).fetchone()

    def claim(self, *, company: str, phone: str = "", status: str, source: str = "", tg: str = "",
              website: str = "", email: str = "", **fields) -> tuple[int | None, str]:
        """Insert a new target unless ANY of its keys is already in the ledger. Returns (id, '') or (None, reason)."""
        if status not in STATUSES:
            raise ValueError(f"unknown status {status}")
        ks = keys_for(company=company, phone=phone, tg=tg, website=website, email=email)
        hit = self.known(ks)
        if hit:
            return None, f"дубль: уже есть «{hit['company']}» ({STATUS_RU.get(hit['status'], hit['status'])})"
        ts = now_iso()
        cols = {"company": company, "phone": norm_phone(phone), "source": source, "status": status,
                "created_at": ts, "updated_at": ts, **fields}
        cur = self.con.execute(
            f"INSERT INTO outreach({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(cols.values()))
        oid = cur.lastrowid
        for k in ks:
            self.con.execute("INSERT OR IGNORE INTO keys(key, outreach_id) VALUES (?,?)", (k, oid))
        self.con.commit()
        self.event(oid, "claim", f"{status} {source}")
        return oid, ""

    def add_keys(self, oid: int, keys: set[str]) -> None:
        for k in keys:
            self.con.execute("INSERT OR IGNORE INTO keys(key, outreach_id) VALUES (?,?)", (k, oid))
        self.con.commit()

    def update(self, oid: int, **fields) -> None:
        fields["updated_at"] = now_iso()
        self.con.execute(f"UPDATE outreach SET {','.join(k + '=?' for k in fields)} WHERE id=?",
                         (*fields.values(), oid))
        self.con.commit()

    def get(self, oid: int) -> sqlite3.Row | None:
        return self.con.execute("SELECT * FROM outreach WHERE id=?", (oid,)).fetchone()

    def by_status(self, *statuses: str) -> list[sqlite3.Row]:
        q = ",".join("?" * len(statuses))
        return self.con.execute(f"SELECT * FROM outreach WHERE status IN ({q}) ORDER BY id", statuses).fetchall()

    def counts(self) -> dict[str, int]:
        return {r[0]: r[1] for r in self.con.execute("SELECT status, COUNT(*) FROM outreach GROUP BY status")}

    # ---------------------------------------------------------------- sending-side bookkeeping
    def sent_today(self, now: datetime | None = None) -> int:
        day = (now or datetime.now(ALMATY)).date().isoformat()
        return self.con.execute(
            "SELECT COUNT(*) FROM outreach WHERE source NOT LIKE 'import:%' AND sent_at LIKE ? "
            "AND status IN ('sent','replied')", (day + "%",)).fetchone()[0]

    def last_sent_at(self) -> datetime | None:
        r = self.con.execute("SELECT MAX(sent_at) FROM outreach WHERE source NOT LIKE 'import:%' AND sent_at<>''").fetchone()
        return datetime.fromisoformat(r[0]) if r and r[0] else None

    def get_state(self, k: str, default: str = "") -> str:
        r = self.con.execute("SELECT v FROM state WHERE k=?", (k,)).fetchone()
        return r[0] if r else default

    def set_state(self, k: str, v: str) -> None:
        self.con.execute("INSERT INTO state(k, v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
        self.con.commit()

    def mark_replied(self, oid: int, text: str, reply_type: str) -> None:
        self.update(oid, status="replied", reply_text=text[:1500], reply_type=reply_type, reply_at=now_iso())
        self.event(oid, "replied", reply_type)

    # ---------------------------------------------------------------- import of everything written before
    def import_history(self, *, leads_csv: Path | None = None, extra_optout: Path | None = None) -> dict:
        """Everyone the owner already wrote to (CRM) goes in as sent/replied; opt-outs and DO_NOT_CONTACT go in as optout.
        Idempotent: running it again adds nothing."""
        res = {"crm_contacted": 0, "crm_replied": 0, "optout": 0, "already_known": 0, "no_phone": 0}
        path = leads_csv or LEADS_CSV
        if path.exists():
            with path.open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            for r in rows:
                name = r.get("company_name", "")
                phone = norm_phone(r.get("whatsapp", "")) or norm_phone(r.get("phone", ""))
                contacted = bool(r.get("contacted_at")) or r.get("status") in (
                    "CONTACTED", "REPLIED", "INTERESTED", "NOT_INTERESTED", "CONVERTED")
                dnc = r.get("do_not_contact", "").upper() == "TRUE" or r.get("status") == "DO_NOT_CONTACT"
                if not (contacted or dnc):
                    continue
                if not phone:
                    res["no_phone"] += 1
                if dnc:
                    status = "optout"
                elif r.get("response"):
                    status = "replied"
                else:
                    status = "sent"
                oid, why = self.claim(
                    company=name, phone=phone, status=status, source="import:crm",
                    website=r.get("website", ""), email=r.get("email", ""),
                    site_status=r.get("website_status", ""), analysis=(r.get("reason_for_outreach") or "")[:300],
                    variant=_classify_variant(r.get("first_message", "")), text=r.get("first_message", ""),
                    sent_at=r.get("contacted_at", ""), reply_text=r.get("response", ""),
                    reply_type=r.get("response_type", ""), reply_at=r.get("contacted_at", "") if r.get("response") else "",
                    notified=1)
                if oid is None:
                    res["already_known"] += 1
                elif status == "optout":
                    res["optout"] += 1
                else:
                    res["crm_contacted"] += 1
                    res["crm_replied"] += status == "replied"
        # opt-out list(s): old data may sit in the project folder, new data on D:
        blocked: set[str] = set()
        for p in {data_dir() / "optout.txt", FALLBACK / "optout.txt", extra_optout or Path("/nonexistent")}:
            if p.exists():
                for line in p.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line and not line.startswith("#"):
                        blocked.add(optout.normalize(line))
        for b in sorted(blocked):
            if b.startswith("tel:"):
                oid, why = self.claim(company="(opt-out) " + b, phone=b[4:], status="optout", source="import:optout", notified=1)
            else:
                oid, why = self.claim(company="(opt-out) " + b, status="optout", source="import:optout",
                                      website=b[5:] if b.startswith("site:") else "", email=b if "@" in b else "", notified=1)
                if oid:
                    self.add_keys(oid, {b})
            res["optout"] += oid is not None
        self.event(None, "import_history", json.dumps(res, ensure_ascii=False))
        return res

    def is_blocked(self, *, phone: str = "", company: str = "") -> bool:
        return self.known(keys_for(company=company, phone=phone)) is not None


# ---------------------------------------------------------------- text-style classifier (for the analysis)
def _classify_variant(text: str) -> str:
    """Rough style bucket of an already-sent first message, used only for the 'what worked' summary."""
    t = (text or "").lower()
    if not t:
        return "unknown"
    if "меня зовут" in t and "сделаю" in t or "могу сделать" in t:
        return "intro+offer"
    if "меня зовут" in t:
        return "intro"
    if "подскажите" in t and "?" in t:
        return "question"
    return "other"
