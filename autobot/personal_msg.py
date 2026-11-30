"""Personal first message built from VERIFIED problems of the business's own site.

Shape (owner's style): greeting + who I am + one or two concrete facts + offer + price/terms +
built-in opt-out. Every fact comes from audit.Issue.fact (evidence-backed). Rule-linted by
message_gen.lint (<=320 chars, one question at most, no banned phrases).
"""
from __future__ import annotations

from .profile import filled

from urllib.parse import urlparse

from .message_gen import lint

OPT_OUT = "Если неактуально, ответьте «нет», и я не буду беспокоить."
_VERBS = ("Заглянул на", "Посмотрел", "Зашёл на")


def _domain(website: str) -> str:
    host = urlparse(website if "//" in website else "//" + website).netloc.split(":")[0]
    return host.lower().removeprefix("www.")


def _fixable(issues: list[dict]) -> bool:
    """True when the problems are local defects (fix them), False when a new site is the honest answer."""
    return not any(i["severity"] >= 3 for i in issues) and len(issues) < 3


@filled
def make_personal_message(*, company: str, website: str, status: str, issues: list[dict],
                          seed: int = 0) -> str:
    """issues: dicts with severity/fact (already filtered to message_ok). Raises ValueError if lint fails."""
    facts = [i["fact"] for i in sorted(issues, key=lambda i: -i["severity"]) if i.get("fact")]
    head = "Здравствуйте! Меня зовут [ИМЯ], я делаю сайты."
    tail = f"Если нужно, назову цену и сроки. {OPT_OUT}"
    dom = _domain(website) if website else ""
    verb = _VERBS[seed % len(_VERBS)]

    if status == "social_only":
        body = ("Увидел, что вместо сайта у вас страница в соцсети. "
                "Могу сделать сайт с каталогом и заявкой в WhatsApp.")
        return lint(f"{head} {body} {tail}")
    if status == "none" or not facts:
        name = (company or "").replace(".", "").strip()[:40]
        body = (f"Не нашёл сайт у «{name}». Могу сделать сайт с каталогом и заявкой в WhatsApp."
                if name else "Не нашёл у вас сайта. Могу сделать сайт с каталогом и заявкой в WhatsApp.")
        return lint(f"{head} {body} {tail}")

    fix = "Могу это поправить." if _fixable(issues) else "Могу сделать новый сайт."
    for n in (2, 1):                      # try two facts, fall back to one if too long
        listed = "; ".join(facts[:n])
        msg = f"{head} {verb} {dom}: {listed}. {fix} {tail}"
        try:
            return lint(msg)
        except ValueError:
            last = msg
    raise ValueError(f"cannot fit a valid personal message for {website}: {last}")
