"""Lead discovery via the official 2GIS Places API (catalog.api.2gis.com/3.0/items).

Free demo key: platform.2gis.com -> API keys. Demo allows ~5 pages x 10 items per query.
Falls back to raising FinderNotReady if no key is configured.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import requests

ITEMS_URL = "https://catalog.api.2gis.com/3.0/items"
# contact_groups is requested but only returned on paid keys; code degrades gracefully.
FIELDS = ("items.point,items.contact_groups,items.reviews,items.rubrics,items.external_content,"
          "items.name_ex,items.address,items.org,items.region_id")


class FinderNotReady(RuntimeError):
    pass


@dataclass
class Candidate:
    name: str
    category: str
    city: str
    firm_id: str = ""
    address: str = ""
    rating: float = 0.0
    reviews: int = 0
    phone: str = ""
    whatsapp: str = ""
    email: str = ""
    website: str = ""
    instagram: str = ""
    legal_name: str = ""
    branch_count: int = 1
    source_urls: list[str] = field(default_factory=list)

    @property
    def has_contact(self) -> bool:
        return bool(self.whatsapp or self.phone or self.email)

    def guessed_domains(self) -> list[str]:
        base = re.sub(r"[^a-z0-9]", "", self.name.lower())
        if not base or len(base) < 3:
            return []
        return [f"{base}.kz", f"{base}.com"]

    def dedup_seed(self) -> dict:
        return dict(company_name=self.name, whatsapp=self.whatsapp or self.phone,
                    email=self.email, website=self.website,
                    source_urls=" ".join(self.source_urls))


def _extract_contacts(item: dict, c: Candidate) -> None:
    for grp in item.get("contact_groups", []) or []:
        for con in grp.get("contacts", []) or []:
            t = (con.get("type") or "").lower()
            val = con.get("value") or con.get("text") or con.get("url") or ""
            if t == "phone" and not c.phone:
                c.phone = re.sub(r"[^\d+]", "", val)
            elif t == "whatsapp" and not c.whatsapp:
                m = re.search(r"\d{9,15}", con.get("url", "") + " " + val)
                c.whatsapp = m.group(0) if m else re.sub(r"\D", "", val)
            elif t == "email" and not c.email:
                c.email = val.strip()
            elif t in ("website", "url", "home") and not c.website:
                if "2gis" not in val and "api.whatsapp" not in val:
                    c.website = val.strip()
            elif t in ("instagram",) and not c.instagram:
                mi = re.search(r"instagram\.com/([A-Za-z0-9_.]+)", con.get("url", "") + " " + val)
                if mi:
                    c.instagram = mi.group(1)
                    c.source_urls.append("https://instagram.com/" + mi.group(1))


def search(query: str, *, api_key: str, region_id: int = 67, lon: float = 76.905,
           lat: float = 43.238, radius_m: int = 25000, pages: int = 3,
           page_size: int = 10, city: str = "Almaty") -> list[Candidate]:
    if not api_key:
        raise FinderNotReady("no TWOGIS_API_KEY configured")
    out: list[Candidate] = []
    for page in range(1, pages + 1):
        params = {
            "q": query, "key": api_key, "fields": FIELDS,
            "page": page, "page_size": page_size, "type": "branch",
            "region_id": region_id, "point": f"{lon},{lat}", "radius": radius_m,
            "locale": "ru_KZ",
        }
        try:
            r = requests.get(ITEMS_URL, params=params, timeout=25)
            data = r.json()
        except Exception as e:  # noqa: BLE001
            raise FinderNotReady(f"2GIS request failed: {e}") from e
        meta = data.get("meta", {})
        if meta.get("code") and int(meta["code"]) >= 400:
            raise FinderNotReady(f"2GIS API error {meta.get('code')}: {meta.get('error', {})}")
        items = (data.get("result", {}) or {}).get("items", []) or []
        if not items:
            break
        for it in items:
            rubrics = it.get("rubrics") or []
            primary = next((x.get("name", "") for x in rubrics if x.get("kind") == "primary"), "")
            rubric = primary or (rubrics[0].get("name", "") if rubrics else "") or query
            rv = it.get("reviews", {}) or {}
            org = it.get("org", {}) or {}
            name = (it.get("name", "") or "").split(",")[0].strip()
            c = Candidate(
                name=name,
                category=rubric,
                city=city,
                firm_id=str(it.get("id", "")),
                address=it.get("address_name", "") or (it.get("address", {}) or {}).get("name", ""),
                rating=float(rv.get("general_rating", 0) or 0),
                reviews=int(rv.get("general_review_count", 0) or 0),
                legal_name=org.get("name", "") or "",
                branch_count=int(org.get("branch_count", 1) or 1),
            )
            if c.firm_id:
                c.source_urls.append(f"https://2gis.kz/{city.lower()}/firm/{c.firm_id}")
            _extract_contacts(it, c)
            if c.name:
                out.append(c)
    return out
