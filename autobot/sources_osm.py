"""Free lead source: OpenStreetMap via Overpass (no key, no registration, ODbL data).

Honest limits: coverage of Kazakh businesses in OSM is thin (Almaty centre: ~350 objects with a
website tag vs tens of thousands in 2GIS). It is good for 'has a site -> audit it' leads and
'social page instead of a site' leads. Absence of a website tag proves NOTHING, so no-site leads
are never produced from OSM alone.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

ENDPOINTS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
UA = {"User-Agent": "LeadHunterResearch/0.2 (local research tool)"}

# city -> (lat, lon, radius_m)
CITIES = {
    "Алматы": (43.238, 76.945, 15000), "Астана": (51.169, 71.449, 14000),
    "Шымкент": (42.315, 69.587, 12000), "Караганда": (49.806, 73.085, 11000),
    "Актобе": (50.283, 57.167, 10000), "Тараз": (42.900, 71.378, 9000),
    "Павлодар": (52.287, 76.967, 9000), "Усть-Каменогорск": (49.948, 82.628, 9000),
    "Семей": (50.411, 80.227, 9000), "Атырау": (47.107, 51.903, 9000),
    "Костанай": (53.214, 63.625, 8000), "Кызылорда": (44.850, 65.500, 8000),
    "Уральск": (51.233, 51.367, 8000), "Петропавловск": (54.866, 69.150, 8000),
    "Актау": (43.650, 51.150, 8000), "Темиртау": (50.054, 72.964, 7000),
    "Туркестан": (43.297, 68.251, 7000), "Кокшетау": (53.283, 69.383, 7000),
    "Талдыкорган": (45.017, 78.373, 7000), "Экибастуз": (51.723, 75.323, 7000),
}
_AMENITY = "^(dentist|clinic|doctors|veterinary|beauty|car_repair|car_wash|driving_school|restaurant|cafe)$"
_WEBSITE_KEYS = ("website", "contact:website", "url")


def build_query(lat: float, lon: float, radius: int) -> str:
    around = f"(around:{radius},{lat},{lon})"
    parts = []
    for key in ("shop", "craft", "office"):
        for w in ("website", "contact:website"):
            parts.append(f'nwr["{key}"]["{w}"]{around};')
    for w in ("website", "contact:website"):
        parts.append(f'nwr["amenity"~"{_AMENITY}"]["{w}"]{around};')
    return f"[out:json][timeout:90];({''.join(parts)});out center tags;"


def _phone(tags: dict) -> str:
    raw = tags.get("phone") or tags.get("contact:phone") or tags.get("contact:mobile") or ""
    return re.split(r"[;,]", raw)[0].strip()


def _clean_site(url: str) -> str:
    u = (url or "").strip()
    if not u:
        return ""
    return u if re.match(r"^https?://", u, re.I) else "https://" + u


def record_from_element(el: dict, city: str) -> dict | None:
    t = el.get("tags") or {}
    name = (t.get("name") or t.get("name:ru") or "").strip()
    site = _clean_site(next((t[k] for k in _WEBSITE_KEYS if t.get(k)), ""))
    if not name or not site:
        return None
    if t.get("brand") or t.get("brand:wikidata"):       # chains / franchises are not our market
        return None
    host = urlparse(site).netloc.lower().removeprefix("www.")
    cat = next((f"{k}={t[k]}" for k in ("shop", "craft", "office", "amenity") if t.get(k)), "")
    key = hashlib.sha1(f"{name.lower()}|{host}".encode("utf-8")).hexdigest()[:12]
    street = " ".join(x for x in (t.get("addr:street", ""), t.get("addr:housenumber", "")) if x)
    return {
        "key": key, "name": name, "city": city, "category": cat, "website": site,
        "phone": _phone(t), "email": (t.get("email") or t.get("contact:email") or "").strip(),
        "whatsapp": (t.get("contact:whatsapp") or "").strip(),
        "instagram": (t.get("contact:instagram") or "").strip(),
        "address": street, "source": f"osm:{el.get('type','')}/{el.get('id','')}",
    }


def harvest_city(city: str, *, log=print, retries: int = 2) -> list[dict]:
    lat, lon, radius = CITIES[city]
    q = build_query(lat, lon, radius)
    last = ""
    for attempt in range(retries + 1):
        for ep in ENDPOINTS:
            try:
                r = requests.post(ep, data={"data": q}, headers=UA, timeout=120)
                if r.status_code == 200:
                    els = r.json().get("elements", [])
                    seen: dict[str, dict] = {}
                    for el in els:
                        rec = record_from_element(el, city)
                        if rec:
                            seen.setdefault(rec["key"], rec)
                    log(f"{city}: {len(els)} objects -> {len(seen)} usable")
                    return list(seen.values())
                last = f"HTTP {r.status_code} from {ep}"
            except (requests.RequestException, ValueError) as e:
                last = f"{ep}: {e}"
        time.sleep(10 * (attempt + 1))
    log(f"{city}: FAILED ({last})")
    return []


def harvest(cities: list[str], out_dir: Path, *, pause: float = 8.0, log=print) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    total = 0
    for i, city in enumerate(cities):
        recs = harvest_city(city, log=log)
        if recs:
            with (out_dir / f"osm_{city}.jsonl").open("w", encoding="utf-8") as f:
                for r in recs:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
        total += len(recs)
        if i < len(cities) - 1:
            time.sleep(pause)      # be a polite guest on a free public service
    return {"cities": len(cities), "records": total}


def load_harvest(out_dir: Path) -> list[dict]:
    rows: dict[str, dict] = {}
    for p in sorted(out_dir.glob("*.jsonl")):
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                rows.setdefault(r["key"], r)
    return list(rows.values())
