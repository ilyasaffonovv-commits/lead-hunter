"""Opt-out list: anyone who asked us to stop is never drafted again.

One value per line in <data_dir>/optout.txt: a phone (digits), an e-mail or a domain.
Lines starting with # are comments.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from .datadir import data_dir

STOP_RX = re.compile(r"(не пишите|не беспокойте|отпишите|удалите (мой )?(номер|контакт)|"
                     r"больше не пиш|прекратите|\bстоп\b|\bstop\b|\bunsubscribe\b)", re.I)


def _path():
    return data_dir() / "optout.txt"


def normalize(value: str) -> str:
    v = (value or "").strip().lower()
    if not v:
        return ""
    if "@" in v or v.startswith(("tel:", "site:")):      # already normalised (re-read from optout.txt)
        return v
    digits = re.sub(r"\D", "", v)
    if len(digits) >= 10 and not re.search(r"[a-zа-я]", v):
        return "tel:" + digits[-10:]
    host = urlparse(v if "//" in v else "//" + v).netloc.split(":")[0]
    return "site:" + re.sub(r"^www\d?\.", "", host or v)


def load() -> set[str]:
    p = _path()
    if not p.exists():
        return set()
    out = set()
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(normalize(line))
    return out


def add(*values: str) -> list[str]:
    have = load()
    added = []
    with _path().open("a", encoding="utf-8") as f:
        for v in values:
            n = normalize(v)
            if n and n not in have:
                f.write(n + "\n")
                have.add(n)
                added.append(n)
    return added


def is_blocked(*, phone: str = "", whatsapp: str = "", email: str = "", website: str = "",
               blocked: set[str] | None = None) -> bool:
    blocked = load() if blocked is None else blocked
    for v in (phone, whatsapp, email, website):
        if v and normalize(v) in blocked:
            return True
    return False


def wants_stop(text: str) -> bool:
    return bool(STOP_RX.search(text or ""))
