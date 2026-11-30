"""Import WhatsApp replies from exported-chat .txt files dropped in inbox/.

How you feed it (manual step, per active chat):
  WhatsApp -> open chat -> ⋮ / contact -> Export chat -> WITHOUT MEDIA
  -> save the .txt into  WEBSITE_LEAD_HUNTER/inbox/

Optional first line in the file to force the match:  # lead: <Company name>

The parser then: matches the file to a CRM lead, splits our vs their messages,
classifies the latest inbound, updates status + response, and appends the full
transcript to leads/conversations/<slug>.md. Processed files move to inbox/processed/.
"""
from __future__ import annotations

import re
from pathlib import Path

from .classify import classify
from .crm import CRM, _norm_name, now_iso
from .dashboard import render as render_dashboard

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "inbox"
PROCESSED = INBOX / "processed"
CONV = ROOT / "leads" / "conversations"

# [12.09.26, 14:03:11] Name: msg     |     12.09.2026, 14:03 - Name: msg
LINE_RX = re.compile(
    r"^\s*[\[\(]?\s*(\d{1,2}[./]\d{1,2}[./]\d{2,4})[,\s]+(\d{1,2}:\d{2}(?::\d{2})?)\s*"
    r"(?:[\]\)]|\s*[-–]\s*)\s*(?:‎)?([^:]{1,60}?):\s?(.*)$"
)


def _parse(text: str) -> tuple[str | None, list[tuple[str, str, str]]]:
    """-> (forced_lead_or_None, [(date, sender, message), ...])"""
    forced = None
    msgs: list[list[str]] = []
    for raw in text.splitlines():
        if raw.lstrip().lower().startswith("# lead:"):
            forced = raw.split(":", 1)[1].strip()
            continue
        m = LINE_RX.match(raw)
        if m:
            date, _t, sender, body = m.groups()
            msgs.append([date, sender.strip(), body.strip()])
        elif msgs and raw.strip():
            msgs[-1][2] += "\n" + raw.strip()  # continuation line
    return forced, [tuple(x) for x in msgs]


def _match_lead(crm: CRM, fname: str, forced: str | None, senders: set[str]) -> dict | None:
    if forced:
        r = crm.get(forced)
        if r:
            return r
    # phone digits in filename or sender names
    digits = re.findall(r"\d{10,15}", fname + " " + " ".join(senders))
    for d in digits:
        dup = crm.find_duplicate({"wa:" + d[-10:]})
        if dup:
            return dup
    # name in "WhatsApp Chat with X"
    m = re.search(r"chat with (.+?)(?:\.txt)?$", fname, re.I) or re.search(r"с (.+?)(?:\.txt)?$", fname, re.I)
    cands = list(senders)
    if m:
        cands.append(m.group(1))
    for c in cands:
        r = crm.get(c)
        if r:
            return r
        nc = _norm_name(c)
        for row in crm.rows:
            if nc and (nc in _norm_name(row["company_name"]) or _norm_name(row["company_name"]) in nc):
                return row
    return None


def _our_senders(msgs, first_message: str) -> set[str]:
    """Guess which sender label is us: the one who sent (a line close to) our first message."""
    fm = re.sub(r"\W+", "", (first_message or "").lower())[:40]
    ours = set()
    for _d, s, body in msgs:
        b = re.sub(r"\W+", "", body.lower())
        if fm and fm[:20] in b:
            ours.add(s)
    return ours


def process_file(path: Path, crm: CRM) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    forced, msgs = _parse(text)
    if not msgs:
        return {"file": path.name, "status": "no_messages_parsed"}
    senders = {s for _d, s, _b in msgs}
    lead = _match_lead(crm, path.name, forced, senders)
    if not lead:
        return {"file": path.name, "status": "no_lead_match", "senders": sorted(senders)}

    name = lead["company_name"]
    ours = _our_senders(msgs, lead.get("first_message", ""))
    # inbound = messages whose sender is not us; if we can't tell, take the non-majority sender
    if not ours and len(senders) == 2:
        # assume the sender that appears first is us only if it matches nothing; otherwise heuristic
        ours = {sorted(senders)[0]}
    inbound = [(d, s, b) for d, s, b in msgs if s not in ours]
    if not inbound:
        return {"file": path.name, "status": "no_inbound", "lead": name}

    last_in = inbound[-1][2]
    rtype = classify(last_in)
    crm.record_reply(name, last_in, rtype)
    crm.save()

    # transcript
    CONV.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", _norm_name(name)).strip("-") or "lead"
    conv = CONV / f"{slug}.md"
    with conv.open("a", encoding="utf-8") as f:
        f.write(f"\n## import {now_iso()} — from {path.name}\n")
        for d, s, b in msgs:
            who = "МЫ" if s in ours else "КЛИЕНТ"
            f.write(f"- [{d}] **{who}** ({s}): {b}\n")
        f.write(f"\n**Классификация последнего ответа клиента:** `{rtype}`\n")

    crm.log("reply_imported", company=name, file=path.name, response_type=rtype,
            inbound_count=len(inbound), last=last_in[:200])
    return {"file": path.name, "status": "ok", "lead": name, "response_type": rtype,
            "inbound": len(inbound)}


def run() -> list[dict]:
    INBOX.mkdir(exist_ok=True)
    PROCESSED.mkdir(exist_ok=True)
    crm = CRM()
    out = []
    for p in sorted(INBOX.glob("*.txt")):
        res = process_file(p, crm)
        out.append(res)
        if res["status"] == "ok":
            p.rename(PROCESSED / p.name)
    if any(r["status"] == "ok" for r in out):
        render_dashboard(crm)
    return out
