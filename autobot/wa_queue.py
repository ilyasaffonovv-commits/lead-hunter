"""Queue builder + analysis of everything written before. Sends nothing.

Candidates (only ones with a VERIFIED reason and a mobile number that can have WhatsApp):
  * dry-run drafts of the draft autopilot (leads/auto/queue/drafted.jsonl, channel whatsapp_assisted);
  * CRM leads not yet contacted, status READY_TO_CONTACT / QUALIFIED / RESEARCHED, with a site state that needs a site.
Directory entries without a verified "no site" are NOT used (a missing link in a directory proves nothing).
Each candidate gets a short analysis + a personal text, and is claimed in the ledger as `queued`.
"""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import optout
from .crm import LEADS_CSV
from .datadir import FALLBACK, data_dir
from .draftqueue import MOBILE_RX, load_audits
from .wa_db import STATUS_RU, WaDB, norm_phone
from .wa_texts import analyse, make_text

NEEDS_SITE = ("none", "marketplace_only", "social_only", "dead_link", "dead", "outdated", "issues", "weak_landing")
CRM_PRE_STATES = ("READY_TO_CONTACT", "QUALIFIED", "RESEARCHED")


def _ledgers() -> list[Path]:
    """drafted.jsonl may live on D: (new) or in the project (written while D: was unplugged): read both."""
    out = []
    for base in (data_dir(), FALLBACK):
        p = base / "queue" / "drafted.jsonl"
        if p.exists() and p not in out:
            out.append(p)
    return out


def candidates() -> list[dict]:
    seen: set[str] = set()
    cands: list[dict] = []
    for p in _ledgers():
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            ph = norm_phone(d.get("contact") or d.get("whatsapp") or d.get("phone") or "")
            if d.get("channel") != "whatsapp_assisted" or not MOBILE_RX.match(ph) or ph in seen:
                continue
            seen.add(ph)
            cands.append({"company": d["company"], "phone": ph, "website": d.get("website", ""),
                          "site_status": d.get("status", ""), "problems": d.get("problems", []),
                          "source": f"draft:{d['id']}", "city": d.get("city", "")})
    manual = data_dir() / "wa_leads_2gis.jsonl"          # firms found in 2GIS (card checked: no site), see docs
    if manual.exists():
        for line in manual.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            ph = norm_phone(d.get("phone", ""))
            if not MOBILE_RX.match(ph) or ph in seen:
                continue
            seen.add(ph)
            cands.append({"company": d["company"], "phone": ph, "website": d.get("website", ""),
                          "site_status": d.get("site_status", "none"), "problems": [],
                          "source": d.get("source", "2gis"), "city": d.get("city", "")})
    if LEADS_CSV.exists():
        with LEADS_CSV.open(encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                if r.get("contacted_at") or r["status"] not in CRM_PRE_STATES or r["website_status"] not in NEEDS_SITE:
                    continue
                ph = norm_phone(r.get("whatsapp", "")) or norm_phone(r.get("phone", ""))
                if not MOBILE_RX.match(ph) or ph in seen:
                    continue
                seen.add(ph)
                cands.append({"company": r["company_name"], "phone": ph, "website": r.get("website", ""),
                              "site_status": r["website_status"], "problems": [], "source": "crm",
                              "city": r.get("city", "")})
    return cands


def build_queue(db: WaDB, *, log=print) -> dict:
    res = Counter()
    blocked = optout.load()
    for c in candidates():
        if optout.is_blocked(phone=c["phone"], website=c["website"], blocked=blocked):
            res["optout"] += 1
            continue
        oid_probe = db.known({"phone:" + c["phone"][-10:]})
        if oid_probe:
            res["duplicate"] += 1
            continue
        try:
            variant, text = make_text(seed=db.con.execute("SELECT COUNT(*) FROM outreach").fetchone()[0],
                                      company=c["company"], site_status=c["site_status"],
                                      website=c["website"], problems=c["problems"])
        except ValueError as e:
            res["text_failed"] += 1
            log(f"текст не прошёл проверку: {c['company']}: {e}")
            continue
        oid, why = db.claim(company=c["company"], phone=c["phone"], status="queued", source=c["source"],
                            website=c["website"], site_status=c["site_status"],
                            analysis=analyse(c["site_status"], c["website"], c["problems"]),
                            variant=variant, text=text)
        res["queued" if oid else "duplicate"] += 1
        if not oid:
            log(f"пропуск {c['company']}: {why}")
    return dict(res)


# ---------------------------------------------------------------- analysis of past outreach
POSITIVE = ("INTERESTED", "ASKING_PRICE", "ASKING_DETAILS", "MAYBE")


def analyse_history(db: WaDB) -> dict:
    """Who answered, who did not, which style of first message got answers. Sample is small: say so."""
    rows = db.con.execute("SELECT * FROM outreach WHERE source LIKE 'import:crm' OR status IN ('sent','replied')").fetchall()
    total = len(rows)
    replied = [r for r in rows if r["status"] == "replied" or r["reply_text"]]
    typ = Counter(r["reply_type"] or "?" for r in replied)
    by_var: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])      # [sent, replied, positive]
    by_site: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for r in rows:
        got = r["status"] == "replied" or bool(r["reply_text"])
        pos = got and (r["reply_type"] in POSITIVE)
        for d, k in ((by_var, r["variant"] or "?"), (by_site, r["site_status"] or "?")):
            d[k][0] += 1
            d[k][1] += got
            d[k][2] += pos
    best = None
    for k, (n, got, pos) in by_var.items():
        if n >= 5 and (best is None or (pos, got) > (by_var[best][2], by_var[best][1])):
            best = k
    return {"total": total, "replied": len(replied), "silent": total - len(replied),
            "reply_types": dict(typ), "by_variant": dict(by_var), "by_site_status": dict(by_site),
            "best_variant": best,
            "replied_list": [(r["company"], r["reply_type"], (r["reply_text"] or "")[:80]) for r in replied],
            "silent_list": [r["company"] for r in rows if not (r["status"] == "replied" or r["reply_text"])]}


def render_analysis(a: dict) -> str:
    L = [f"Всего писали: {a['total']} · ответили: {a['replied']} · молчат: {a['silent']}"]
    if a["total"]:
        L.append(f"Доля ответов: {a['replied'] * 100 // a['total']}%")
    L.append("Типы ответов: " + ", ".join(f"{k}={v}" for k, v in sorted(a["reply_types"].items())))
    t = a["reply_types"]
    live = a["replied"] - t.get("BOT_REPLY", 0) - t.get("WRONG_CONTACT", 0)
    L.append(f"Живых ответов от людей: {live} (без автоответчиков и «не тот номер»); "
             f"с интересом/вопросом: {sum(t.get(k, 0) for k in POSITIVE)}")
    L.append("\nПо стилю первого сообщения (писали / ответили / живой интерес):")
    for k, (n, got, pos) in sorted(a["by_variant"].items(), key=lambda x: -x[1][0]):
        L.append(f"  {k:14} {n:3} / {got:3} / {pos:3}")
    L.append("\nПо ситуации с сайтом:")
    for k, (n, got, pos) in sorted(a["by_site_status"].items(), key=lambda x: -x[1][0]):
        L.append(f"  {k:16} {n:3} / {got:3} / {pos:3}")
    if a["best_variant"]:
        L.append(f"\nЛучший по результату стиль: {a['best_variant']} (выборка маленькая, это ориентир, а не закон)")
    else:
        L.append("\nНадёжного победителя среди стилей нет: меньше 5 сообщений на стиль.")
    return "\n".join(L)
