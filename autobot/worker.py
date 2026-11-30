"""Autonomous cycle: find -> qualify -> dedupe -> CRM -> message -> queue -> send -> dashboard."""
from __future__ import annotations

import itertools
import json
from pathlib import Path

from . import config as configmod
from .crm import CRM
from .dashboard import render as render_dashboard
from .finder import FinderNotReady, search
from .message_gen import make_first_message
from .messaging import build_channel
from .qualify import check_site, is_lead, prefilter
from .sendqueue import run_queue

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "leads" / ".worker_state.json"


def _next_query(cfg) -> str:
    qs = cfg.queries or ["мебель на заказ"]
    st = {}
    if STATE.exists():
        st = json.loads(STATE.read_text(encoding="utf-8"))
    i = int(st.get("query_index", 0)) % len(qs)
    st["query_index"] = (i + 1) % len(qs)
    STATE.write_text(json.dumps(st), encoding="utf-8")
    return qs[i]


def discover(cfg, crm: CRM, query: str | None = None) -> dict:
    query = query or _next_query(cfg)
    geo = cfg.geo
    added, dups, rejected, examined = 0, 0, 0, 0
    detail: list[str] = []
    cands = search(
        query, api_key=cfg.env.get("TWOGIS_API_KEY", ""),
        region_id=int(geo.get("region_id", 16)), lon=float(geo.get("center_lon", 76.905)),
        lat=float(geo.get("center_lat", 43.238)), radius_m=int(geo.get("radius_m", 25000)),
        pages=3, city=geo.get("city", "Almaty"))
    cap = int(cfg.limits.get("max_new_leads_per_run", 20))
    max_branches = int(cfg.qualify.get("max_branches", 3))
    for c in cands:
        if added >= cap:
            break
        examined += 1
        if crm.find_duplicate(set(_seed_keys(c))):
            dups += 1
            continue
        if c.branch_count > max_branches:
            rejected += 1
            detail.append(f"reject {c.name}: chain ({c.branch_count} филиалов)")
            continue
        pf_ok, pf_why = prefilter(name=c.name, category=c.category, rating=c.rating,
                                  reviews=c.reviews, cfg=cfg.qualify)
        if not pf_ok:
            rejected += 1
            detail.append(f"reject {c.name}: {pf_why}")
            continue
        verdict = check_site(c.website, c.guessed_domains())
        ok, why = is_lead(verdict, rating=c.rating, reviews=c.reviews, cfg=cfg.qualify)
        if not ok:
            rejected += 1
            detail.append(f"reject {c.name}: {why}")
            continue
        msg = make_first_message(company_name=c.name, category=c.category,
                                 website_status=verdict.status)
        entity = f" [{c.legal_name}]" if c.legal_name else ""
        needs = []
        if verdict.status == "unknown":
            needs.append("SITE_CHECK")
        if not c.has_contact:
            needs.append("CONTACT")
        note = verdict.detail
        if needs:
            note += " | NEEDS_" + "+".join(needs) + " (2GIS free API: no website/contact fields)"

        # RESEARCHED = candidate pending resolution; QUALIFIED/READY only when we actually know
        if needs:
            target = "RESEARCHED"
        elif c.has_contact:
            target = "READY_TO_CONTACT"
        else:
            target = "QUALIFIED"

        row, res = crm.add_lead(
            company_name=c.name, category=c.category, city=c.city,
            website=verdict.url or c.website,
            website_status=verdict.status,
            reason_for_outreach=f"{verdict.detail}; рейтинг {c.rating}/{c.reviews} отзывов{entity}",
            whatsapp=c.whatsapp, email=c.email, phone=c.phone,
            contact_channel=cfg.first_contact_channel if c.has_contact else "",
            contact_source="; ".join(c.source_urls[:1]) or "2gis",
            source_urls=" | ".join(c.source_urls),
            rating=c.rating, review_count=c.reviews,
            status="RESEARCHED", first_message=msg, notes=note)
        if row:
            if target != "RESEARCHED":
                crm.set_status(c.name, "QUALIFIED")
                if target != "QUALIFIED":
                    crm.set_status(c.name, target)
            added += 1
        else:
            dups += 1
    crm.save()
    crm.log("discovery_cycle", query=query, examined=examined, added=added,
            duplicates=dups, rejected=rejected)
    return {"query": query, "examined": examined, "added": added, "duplicates": dups,
            "rejected": rejected, "detail": detail}


def _seed_keys(c):
    from .crm import dedup_keys_for
    s = c.dedup_seed()
    return dedup_keys_for(**s)


def cycle(config_path=None) -> dict:
    cfg = configmod.load(config_path)
    crm = CRM()
    out: dict = {"mode": cfg.mode, "live": cfg.is_live}

    # 1) discovery (optional — needs 2GIS key)
    try:
        out["discovery"] = discover(cfg, crm)
    except FinderNotReady as e:
        out["discovery"] = {"error": str(e)}

    # 2) send queue
    channel = build_channel(cfg.first_contact_channel, cfg, live=cfg.is_live)
    rep = run_queue(crm, channel, cfg)
    out["send"] = {"attempted": rep.attempted, "sent": rep.sent, "simulated": rep.simulated,
                   "skipped": rep.skipped, "blocked": rep.blocked, "errors": rep.errors,
                   "lines": rep.lines}

    # 3) dashboard
    render_dashboard(crm)
    out["counts"] = crm.counts()
    return out
