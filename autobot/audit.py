"""Website audit: fetch a public homepage politely and list CONCRETE, evidence-backed problems.

Rules: never accuse without evidence. Every Issue carries `evidence`; only issues with
message_ok=True and a non-empty `fact` may be quoted to the business. Bot-blocks (403/429,
challenge pages) are 'inconclusive', never a problem. A defect seen once is re-checked before it
counts. Load: 1-2 requests for the homepage + at most MAX_LINKS link probes, with pauses.
"""
from __future__ import annotations

import json
import re
import socket
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from requests.exceptions import ConnectionError as ReqConnectionError
from requests.exceptions import SSLError, Timeout

UA = {"User-Agent": "Mozilla/5.0 (compatible; LeadHunterAudit/1.0; +local-research)",
      "Accept-Language": "ru,en;q=0.8"}
SLOW_SECONDS = 4.0
MAX_LINKS = 12
LINK_PAUSE = 0.4
DEPRECATED_TAGS = ("font", "marquee", "center", "blink", "frameset", "frame", "applet")
CHALLENGE_MARKERS = ("just a moment", "cf-chl", "captcha", "attention required", "ddos-guard",
                     "checking your browser")
PARKED_STRONG = ("domain is for sale", "this domain may be for sale", "buy this domain",
                 "домен продаётся", "домен продается", "welcome to nginx", "index of /",
                 "apache2 ubuntu default page", "renew subscription", "account suspended",
                 "default web site page")
PARKED_WEAK = ("сайт в разработке", "under construction", "coming soon", "скоро открытие")
SOCIAL_HOSTS = ("instagram.com", "facebook.com", "vk.com", "t.me", "taplink.", "linktr.ee",
                "wa.me", "api.whatsapp.com", "2gis.", "olx.kz", "kaspi.kz", "satu.kz", "youtube.com")
ASSET_RX = re.compile(r"\.(pdf|jpe?g|png|gif|webp|svg|zip|rar|docx?|xlsx?|mp4|mp3)(\?|$)", re.I)
CTA_SKIP = ("#", "mailto:", "tel:", "javascript:", "sms:", "whatsapp:", "viber:", "tg:")


@dataclass
class Issue:
    code: str
    severity: int          # 3 = site unusable, 2 = clear defect, 1 = minor / informational
    fact: str              # short Russian phrase, safe to quote to the business ("" = internal)
    evidence: str
    message_ok: bool = True


@dataclass
class AuditResult:
    url: str
    final_url: str = ""
    status: str = "inconclusive"   # dead | issues | ok | inconclusive | social_only
    issues: list[Issue] = field(default_factory=list)
    load_seconds: float = 0.0
    checked_at: str = ""
    note: str = ""

    def message_issues(self) -> list[Issue]:
        keep = [i for i in self.issues if i.message_ok and i.fact]
        return sorted(keep, key=lambda i: -i.severity)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- HTML analysis (pure)
class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.viewport = False
        self.has_form = False
        self.tags: Counter = Counter()
        self.links: list[dict] = []
        self.text_parts: list[str] = []
        self.scripts: list[str] = []
        self._a: dict | None = None
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        self.tags[tag] += 1
        if tag == "meta" and a.get("name", "").lower() == "viewport":
            self.viewport = True
        elif tag == "form":
            self.has_form = True
        elif tag == "script":
            self._skip += 1
            if a.get("src"):
                self.scripts.append(a["src"])
        elif tag == "style":
            self._skip += 1
        elif tag == "a":
            self._a = {"href": a.get("href", "").strip(), "text": "", "attrs": a}
            self.links.append(self._a)

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        elif tag == "a":
            self._a = None

    def handle_data(self, data):
        if self._skip:
            return
        d = data.strip()
        if not d:
            return
        self.text_parts.append(d)
        if self._a is not None:
            self._a["text"] = (self._a["text"] + " " + d).strip()


def _parse(html: str) -> _Page:
    p = _Page()
    try:
        p.feed(html)
        p.close()
    except Exception:  # noqa: BLE001 - malformed HTML must not kill the audit
        pass
    return p


def _norm_host(netloc: str) -> str:
    return re.sub(r"^www\d?\.", "", netloc.lower().split(":")[0])


def internal_links(html: str, base_url: str) -> list[tuple[str, str]]:
    """Distinct same-site page links as (url, anchor_text)."""
    p = _parse(html)
    host = _norm_host(urlparse(base_url).netloc)
    seen: dict[str, str] = {}
    for l in p.links:
        href = l["href"]
        if not href or href.lower().startswith(CTA_SKIP):
            continue
        url = urljoin(base_url, href).split("#")[0]
        pu = urlparse(url)
        if pu.scheme not in ("http", "https") or _norm_host(pu.netloc) != host:
            continue
        if ASSET_RX.search(pu.path) or url.rstrip("/") == base_url.rstrip("/"):
            continue
        seen.setdefault(url, l["text"][:40])
    return list(seen.items())


def copyright_year(text: str) -> int | None:
    years = [int(m.group(1)) for m in
             re.finditer(r"(?:©|&copy;|copyright|\(c\))\s*(?:\d{4}\s*[-–—]\s*)?(\d{4})", text, re.I)]
    years = [y for y in years if 1995 <= y <= 2100]
    return max(years) if years else None


def looks_parked(html: str, text_len: int) -> str:
    low = html.lower()
    for m in PARKED_STRONG:
        if m in low:
            return m
    if text_len < 3000:
        for m in PARKED_WEAK:
            if m in low:
                return m
    return ""


def analyze_html(html: str, now_year: int | None = None) -> tuple[list[Issue], dict]:
    year = now_year or datetime.now().year
    p = _parse(html)
    text = " ".join(p.text_parts)
    issues: list[Issue] = []

    if not p.viewport and len(html) > 800:
        issues.append(Issue("no_mobile", 2,
                            "на телефоне сайт открывается в компьютерной версии, без адаптации",
                            "в <head> нет <meta name=viewport>"))

    cy = copyright_year(text)
    if cy and cy <= year - 3:
        issues.append(Issue("old_copyright", 2, f"внизу страницы указан {cy} год",
                            f"© {cy} в тексте страницы"))

    dep = {t: p.tags[t] for t in DEPRECATED_TAGS if p.tags[t]}
    if len(dep) >= 2 or ".swf" in html.lower():
        issues.append(Issue("deprecated_markup", 1, "",
                            f"устаревшие теги/Flash: {dep or 'swf'}", message_ok=False))

    if any(re.search(r"jquery[-./]?(?:min)?[-.]?1\.\d", s, re.I) for s in p.scripts):
        issues.append(Issue("old_jquery", 1, "", "подключён jQuery 1.x", message_ok=False))

    hrefs = " ".join(l["href"].lower() for l in p.links)
    if not (p.has_form or any(k in hrefs for k in ("tel:", "mailto:", "wa.me", "whatsapp", "t.me"))):
        issues.append(Issue("no_contact", 1, "", "на главной нет ссылок tel:/wa.me/форм (мог быть JS-виджет)",
                            message_ok=False))

    facts = {"text_len": len(text), "copyright_year": cy, "viewport": p.viewport}
    return issues, facts


# ---------------------------------------------------------------- network
def _normalize(url: str) -> str:
    u = (url or "").strip()
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u.lstrip("/")
    return u


def _resolves(host: str) -> bool:
    try:
        socket.getaddrinfo(host, None)
        return True
    except socket.gaierror:
        return False


def _get(url: str, *, verify: bool = True, timeout: int = 12):
    t0 = time.perf_counter()
    try:
        r = requests.get(url, headers=UA, timeout=timeout, allow_redirects=True, verify=verify)
        return r, time.perf_counter() - t0, ""
    except SSLError:
        return None, 0.0, "ssl"
    except Timeout:
        return None, time.perf_counter() - t0, "timeout"
    except ReqConnectionError:
        return None, 0.0, "conn"
    except requests.RequestException:
        return None, 0.0, "other"


def _probe(url: str) -> int:
    """Status code of a link (0 = could not tell). HEAD first, GET when HEAD is refused."""
    try:
        r = requests.head(url, headers=UA, timeout=10, allow_redirects=True)
        if r.status_code in (403, 405, 501):
            r = requests.get(url, headers=UA, timeout=10, allow_redirects=True, stream=True)
            r.close()
        return r.status_code
    except requests.RequestException:
        return 0


def _blocked_by_bot_wall(code: int, low: str) -> bool:
    return code in (401, 403, 429, 503) or (code != 200 and any(m in low[:6000] for m in CHALLENGE_MARKERS))


def audit_site(url: str, *, check_links: bool = True) -> AuditResult:
    url = _normalize(url)
    res = AuditResult(url=url, checked_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    parsed = urlparse(url)
    host = parsed.netloc.split(":")[0]
    if not host or not _resolves(host):
        time.sleep(2)
        if not host or not _resolves(host):
            res.status = "dead"
            res.issues.append(Issue("unreachable", 3, "сайт сейчас не открывается",
                                    f"DNS: {host or url} не найден (две проверки)"))
            return res

    https_url = parsed._replace(scheme="https").geturl()
    http_url = parsed._replace(scheme="http").geturl()
    resp, secs, err = _get(https_url)
    if resp is None and err == "ssl":
        resp2, secs2, _ = _get(https_url, verify=False)
        if resp2 is not None:      # only a certificate problem if the site opens once verification is off
            res.issues.append(Issue("ssl_error", 3,
                                    "браузер показывает предупреждение о небезопасном соединении",
                                    "ошибка сертификата на https, без проверки сайт открывается"))
            resp, secs, err = resp2, secs2, ""
    http_only = False
    if resp is None:
        resp, secs, err2 = _get(http_url)
        http_only = resp is not None
        if resp is None:           # one retry for both schemes before calling it dead
            time.sleep(3)
            resp, secs, _ = _get(https_url)
            if resp is None:
                resp, secs, _ = _get(http_url)
                http_only = resp is not None
    if resp is None:
        res.status = "dead"
        res.issues.append(Issue("unreachable", 3, "сайт сейчас не открывается",
                                f"https/http не отвечают (две попытки): {err}"))
        return res

    res.final_url = str(resp.url)
    res.load_seconds = round(secs, 2)
    code = resp.status_code
    body = resp.text or ""
    low = body.lower()

    if _blocked_by_bot_wall(code, low):
        res.status = "inconclusive"
        res.note = f"HTTP {code} / защита от ботов: не оцениваю"
        res.issues = [i for i in res.issues if i.code != "unreachable"]
        return res

    final_host = _norm_host(urlparse(res.final_url).netloc)
    if any(s in final_host for s in SOCIAL_HOSTS):
        res.status = "social_only"
        res.issues.append(Issue("social_only", 3, "вместо сайта у вас страница в соцсети или на площадке",
                                f"адрес ведёт на {final_host}"))
        return res

    if code in (404, 410) or code >= 500:
        code2 = _get(res.final_url)[0]
        if code2 is None or code2.status_code in (404, 410) or code2.status_code >= 500:
            res.status = "dead"
            res.issues.append(Issue("http_error", 3, f"главная страница отдаёт ошибку {code}",
                                    f"HTTP {code} дважды"))
            return res

    text_len = len(re.sub(r"<[^>]+>", " ", body))
    parked = looks_parked(body, text_len)
    if parked:
        res.status = "dead"
        res.issues.append(Issue("parked", 3, "по адресу сайта сейчас заглушка, а не сайт",
                                f"маркер «{parked}»"))
        return res

    if http_only and urlparse(res.final_url).scheme == "http":
        res.issues.append(Issue("no_https", 2, "сайт открывается без HTTPS, браузер пишет «Не защищено»",
                                "https не отвечает, работает только http"))

    if secs > SLOW_SECONDS:
        _, secs2, _ = _get(res.final_url)
        secs = min(secs, secs2) if secs2 else secs
        res.load_seconds = round(secs, 2)
        if secs > SLOW_SECONDS:
            res.issues.append(Issue("slow", 2, f"страница открывается долго, у меня около {round(secs)} секунд",
                                    f"{secs:.1f} с до полной загрузки HTML"))

    html_issues, _facts = analyze_html(body)
    res.issues.extend(html_issues)

    if check_links:
        broken: list[tuple[str, str, int]] = []
        for lurl, text in internal_links(body, res.final_url)[:MAX_LINKS]:
            c = _probe(lurl)
            if c in (404, 410) and _probe(lurl) in (404, 410):
                broken.append((lurl, text, c))
            time.sleep(LINK_PAUSE)
        if broken:
            lurl, text, c = next(((u, t, c) for u, t, c in broken if t), broken[0])
            path = urlparse(lurl).path or "/"
            what = f"кнопка «{text}»" if text else f"ссылка {path}"
            extra = f", и ещё {len(broken) - 1}" if len(broken) > 1 else ""
            res.issues.append(Issue("broken_links", 2, f"{what} ведёт на несуществующую страницу{extra}",
                                    "; ".join(f"{u} -> {c}" for u, _, c in broken[:5])))

    res.status = "issues" if any(i.message_ok and i.fact and i.severity >= 2 for i in res.issues) else "ok"
    return res


# ---------------------------------------------------------------- batch
def _load_done(path: Path, max_age_days: int) -> set[str]:
    done: set[str] = set()
    if not path.exists():
        return done
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
            ts = datetime.strptime(r["audit"]["checked_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            if ts >= cutoff:
                done.add(r["key"])
        except (ValueError, KeyError):
            continue
    return done


def audit_many(rows: list[dict], out_path: Path, *, limit: int | None = None, pause: float = 1.0,
               max_age_days: int = 14, log=print) -> dict:
    """rows: harvest records (need 'key' and 'website'). Appends one JSON line per site to out_path."""
    done = _load_done(out_path, max_age_days)
    todo = [r for r in rows if r.get("website") and r["key"] not in done]
    if limit:
        todo = todo[:limit]
    counts: Counter = Counter()
    with out_path.open("a", encoding="utf-8") as f:
        for i, r in enumerate(todo, 1):
            res = audit_site(r["website"])
            counts[res.status] += 1
            f.write(json.dumps({"key": r["key"], "audit": res.to_dict()}, ensure_ascii=False) + "\n")
            f.flush()
            log(f"[{i}/{len(todo)}] {r.get('name','')[:30]:30} {res.status:12} "
                f"{', '.join(i.code for i in res.issues) or '-'}")
            time.sleep(pause)
    return dict(counts) | {"skipped_recent": len(rows) - len(todo) if not limit else 0}
