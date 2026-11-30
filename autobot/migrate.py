"""One-off: upgrade an older leads.csv to the current schema (idempotent)."""
from __future__ import annotations

import csv
from pathlib import Path

from .crm import FIELDS, LEADS_CSV, dedup_keys_for

STATUS_MAP = {
    "READY": "READY_TO_CONTACT", "DRAFT_READY": "READY_TO_CONTACT", "": "QUALIFIED",
    "CONTACTED": "CONTACTED", "REPLIED": "REPLIED", "NOT_INTERESTED": "NOT_INTERESTED",
    "IN_DIALOG": "REPLIED", "WON": "WON", "CLOSED_NO_RESPONSE": "CLOSED_NO_RESPONSE",
}


def migrate(path: Path = LEADS_CSV) -> None:
    if not path.exists():
        print("no leads.csv — nothing to migrate")
        return
    with path.open(encoding="utf-8", newline="") as f:
        old = list(csv.DictReader(f))
    if old and set(FIELDS).issubset(old[0].keys()):
        print("already on current schema")
        return

    rows = []
    for o in old:
        status = STATUS_MAP.get((o.get("status") or o.get("contact_status") or "").upper().strip(),
                                "QUALIFIED")
        r = {k: "" for k in FIELDS}
        r.update({
            "company_name": o.get("company_name", ""),
            "category": o.get("category", ""),
            "city": o.get("city", "Almaty"),
            "website": o.get("website", ""),
            "website_status": o.get("website_status", "none"),
            "reason_for_outreach": o.get("reason_for_outreach", ""),
            "whatsapp": o.get("whatsapp", ""),
            "email": o.get("email", ""),
            "phone": o.get("phone", ""),
            "contact_channel": o.get("contact_channel", ""),
            "contact_source": o.get("contact_source", "2gis"),
            "source_urls": o.get("source_urls", ""),
            "rating": o.get("rating", ""),
            "review_count": o.get("review_count", ""),
            "status": status,
            "contacted_at": o.get("contacted_at", ""),
            "first_message": o.get("first_message", ""),
            "response": o.get("response", "") or o.get("last_response", ""),
            "response_type": o.get("response_type", ""),
            "do_not_contact": (o.get("do_not_contact", "FALSE") or "FALSE").upper(),
            "notes": o.get("notes", ""),
        })
        r["dedup_keys"] = " ".join(sorted(dedup_keys_for(
            company_name=r["company_name"], whatsapp=r["whatsapp"], email=r["email"],
            website=r["website"], source_urls=r["source_urls"])))
        rows.append(r)

    bak = path.with_suffix(".csv.bak")
    path.replace(bak)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"migrated {len(rows)} rows -> {path.name} (backup: {bak.name})")
