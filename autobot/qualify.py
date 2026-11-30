"""Website presence check + 'does this business need a site?' decision."""
from __future__ import annotations

import re
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

UA = {"User-Agent": "Mozilla/5.0 (compatible; LeadHunterBot/0.1; +local-research)"}

MARKETPLACE_HOSTS = ("satu.kz", "instagram.com", "taplink.", "linktr.ee", "t.me",
                     "facebook.com", "flowwow.", "kaspi.kz", "wildberries", "ozon.")
BUILDER_MARKERS = ("tilda", "taplink", "readymag", "wixsite", "nethouse", "craftum",
                   "platformalp", "b12.io", "ukit", "site123")


@dataclass
class SiteVerdict:
    status: str            # none | marketplace_only | weak_landing | dead_link | outdated | ok
    score: int             # 0..10  (lower => stronger need for a new site)
    detail: str
    url: str = ""


def _get(url: str, timeout: int = 12) -> requests.Response | None:
    try:
        return requests.get(url, headers=UA, timeout=timeout, allow_redirects=True)
    except requests.RequestException:
        return None


def _domain_exists(host: str) -> bool:
    try:
        socket.getaddrinfo(host, 443)
        return True
    except socket.gaierror:
        return False


def check_site(website: str | None, guessed_domains: list[str] | None = None) -> SiteVerdict:
    """website: an explicit URL from the directory card (may be empty).
    guessed_domains: brand-based guesses to probe when no explicit URL."""
    def _norm(u: str) -> str:
        u = u.strip()
        u = re.sub(r"^https?://", "", u, flags=re.I).strip("/")
        return "https://" + u if u else ""

    candidates: list[str] = []
    if website:
        c = _norm(website)
        if c:
            candidates.append(c)
    for g in (guessed_domains or []):
        c = _norm(g)
        if c:
            candidates.append(c)

    if not candidates:
        # no explicit site from the directory and nothing to probe -> we simply don't know
        return SiteVerdict("unknown", 5, "no site in source data; contact resolution needed")

    resolved_any = False
    for url in candidates:
        host = urlparse(url).netloc.lower()
        if host and not _domain_exists(host.split(":")[0]):
            continue
        resp = _get(url)
        if resp is None:
            continue
        resolved_any = True
        final = str(resp.url).lower()
        code = resp.status_code
        body = resp.text.lower() if resp.text else ""

        if code >= 400 or "404" in (resp.text[:200].lower() if resp.text else "") and len(body) < 1500:
            return SiteVerdict("dead_link", 1, f"{url} -> HTTP {code} / not found", url)
        if any(h in final for h in MARKETPLACE_HOSTS):
            return SiteVerdict("marketplace_only", 2, f"{url} -> redirects to marketplace ({final})", url)

        internal_links = len(set(re.findall(r'href="(/[^"#?]{2,})"', body)))
        text_len = len(re.sub(r"<[^>]+>", " ", body))
        is_builder = any(b in body for b in BUILDER_MARKERS)
        has_viewport = "name=\"viewport\"" in body

        if internal_links <= 1 and text_len < 6000:
            return SiteVerdict("weak_landing", 3, f"{url} -> one-page landing (links={internal_links}, text~{text_len})", url)
        if is_builder and internal_links < 6:
            return SiteVerdict("weak_landing", 4, f"{url} -> site-builder template, thin structure", url)
        if not has_viewport:
            return SiteVerdict("outdated", 5, f"{url} -> no mobile viewport, likely dated", url)
        return SiteVerdict("ok", 8, f"{url} -> working multi-page site ({internal_links} sections)", url)

    if website and not resolved_any:
        return SiteVerdict("dead_link", 1, f"{website} does not resolve / unreachable", website)
    return SiteVerdict("unknown", 5, "brand-domain guesses did not resolve; contact resolution needed")


def prefilter(*, name: str, category: str, rating: float, reviews: int, cfg: dict) -> tuple[bool, str]:
    """Cheap checks before any HTTP — rating band, chain/brand/rubric blocklists."""
    q = cfg
    low_name = " " + name.lower() + " "
    for tok in q.get("skip_name_contains", []):
        if tok.lower() in low_name:
            return False, f"brand/franchise token '{tok.strip()}'"
    for rub in q.get("skip_rubrics", []):
        if rub.lower() in (category or "").lower():
            return False, f"rubric '{category}' always has a corporate site"
    if rating and rating < float(q.get("min_rating", 4.3)):
        return False, f"rating {rating} < {q.get('min_rating')}"
    if reviews < int(q.get("min_reviews", 15)):
        return False, f"reviews {reviews} < {q.get('min_reviews')}"
    if reviews > int(q.get("max_reviews", 1200)):
        return False, f"reviews {reviews} > {q.get('max_reviews')} (large established player)"
    return True, "passes prefilter"


def is_lead(verdict: SiteVerdict, *, rating: float, reviews: int, cfg: dict) -> tuple[bool, str]:
    q = cfg
    ok_states = set(q.get("lead_website_states",
                          ["none", "marketplace_only", "weak_landing", "dead_link", "outdated"]))
    if verdict.status == "ok" and q.get("reject_if_site_ok", True):
        return False, "already has a working modern site"
    if verdict.status == "unknown":
        return True, "candidate — website unknown, needs contact/site resolution"
    if verdict.status not in ok_states:
        return False, f"website status '{verdict.status}' not a target"
    return True, f"needs site: {verdict.status} (score {verdict.score})"
