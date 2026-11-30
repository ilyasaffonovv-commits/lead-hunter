"""Personal first-message texts for outbound WhatsApp: 4 phrasings per situation, company details substituted.

Pure functions, no AI at send time: everything is template + the facts the site audit already verified.
Every text passes message_gen.lint (no banned phrases, <=320 chars, one question at most) and carries the
opt-out line. The variant is picked deterministically from the target id, so the same target always gets the
same text and the analysis can compare variants fairly.
"""
from __future__ import annotations

from .profile import filled

import re
from urllib.parse import urlparse

from .message_gen import lint

SITUATIONS = ("none", "social_only", "dead", "issues")


def clean_name(name: str) -> str:
    n = re.sub(r"\s+", " ", (name or "").replace('"', "").replace("«", "").replace("»", "")).strip()
    n = re.sub(r"^(ИП|ТОО|АО)\s+", "", n)
    return n[:40].strip()


def _host(website: str) -> str:
    h = urlparse(website if "//" in (website or "") else "//" + (website or "")).netloc.split(":")[0].lower()
    return h.removeprefix("www.")


def situation(site_status: str, website: str = "") -> str:
    s = (site_status or "").lower()
    if s in ("none", ""):
        return "none"
    if s in ("social_only", "marketplace_only"):
        return "social_only"
    if s in ("dead", "dead_link"):
        return "dead"
    return "issues"


def analyse(site_status: str, website: str, problems: list[str]) -> str:
    """Short human-readable note stored next to the target: has a site? what is wrong with it?"""
    sit = situation(site_status, website)
    if sit == "none":
        return "сайта нет (проверено по карточке 2ГИС/Instagram)"
    if sit == "social_only":
        return f"вместо сайта соцсеть/площадка ({_host(website) or 'ссылка'})"
    what = "; ".join(problems[:2]) if problems else "есть замечания"
    return f"сайт {_host(website)}: {what}"


OPT = "Если неактуально, просто напишите, не буду беспокоить."
PRICES = "лендинг от XX ₸, сайт от YY ₸"       # the owner's real prices, do not invent others


def _variants(sit: str, name: str, host: str, fact: str) -> list[str]:
    """Style (the owner's brief 07.11): живой человек, не шаблонный бот. Имя [ИМЯ]. Коротко, спокойно, без давления,
    один вопрос, только проверенные факты; из обещаний только то, что [ИМЯ] сам говорил (пример страницы, цены)."""
    # 12.11.2026: тексты переписаны с «я делаю сайты» на результат для владельца (клиенты и заявки).
    # Старые варианты шли под буквами A-D, новые идут под E-H, чтобы разбор ответов их не смешивал.
    nm = f"«{name}»" if name else "вашу компанию"
    at = f"у «{name}»" if name else "у вас"
    to = f"к «{name}»" if name else "к вам"
    if sit in ("none", "social_only"):
        gap = "сайта у вас, кажется, нет" if sit == "none" else "вместо сайта у вас, похоже, только страница в соцсети"
        gap2 = "нет сайта" if sit == "none" else "только страница в соцсети, без сайта"
        return [
            f"Здравствуйте! Меня зовут [ИМЯ]. Увидел {nm}: {gap}. Тем, кто ищет такие услуги в поиске, вас сложнее найти. "
            f"Могу сделать страницу, с которой заявки идут вам прямо в WhatsApp. Показать пример? {OPT}",
            f"Добрый день! Я [ИМЯ]. Подскажите, откуда {to} сейчас приходит больше клиентов: из 2ГИС, Instagram или по знакомству? "
            f"Спрашиваю, потому что делаю сайты, которые приводят заявки из поиска. {OPT}",
            f"Здравствуйте, меня зовут [ИМЯ]. Посмотрел {nm}: {gap}. Могу сделать сайт, чтобы новые клиенты "
            f"находили вас в поиске сами и сразу писали в WhatsApp, {PRICES}. Рассказать подробнее? {OPT}",
            f"Здравствуйте! [ИМЯ], делаю сайты для бизнеса. Сейчас {at} {gap2}, и из поиска вас найти сложно. "
            f"Лендинг делаю за 3 дня, сложностей с вашей стороны почти не будет. Прислать пример такой страницы? {OPT}",
        ]
    where = host or "вашем сайте"
    return [
        f"Здравствуйте! Меня зовут [ИМЯ], я делаю сайты. Зашёл на {where} и заметил: {fact}. Из-за такого "
        f"посетители часто уходят, не написав, а исправить это можно без больших переделок. Показать, как? {OPT}",
        f"Добрый день! Я [ИМЯ], занимаюсь сайтами. Посмотрел {where}: {fact}. "
        f"Подскажите, с сайта вам сейчас приходят заявки? Если мало, могу показать, что поправить. {OPT}",
        f"Здравствуйте, меня зовут [ИМЯ]. Заглянул на {where}: {fact}. Могу поправить так, чтобы люди с сайта "
        f"сразу писали вам в WhatsApp, или собрать новый, {PRICES}. Рассказать подробнее? {OPT}",
        f"Здравствуйте! [ИМЯ], делаю сайты. По {where}: {fact}. "
        f"Есть пара идей, как сделать, чтобы с него приходило больше заявок. Прислать их коротко? {OPT}",
    ]


@filled
def make_text(*, seed: int, company: str, site_status: str, website: str = "", problems: list[str] | None = None
              ) -> tuple[str, str]:
    """Returns (variant_id, text). variant_id looks like 'none/B'. Raises ValueError when nothing passes lint."""
    sit = situation(site_status, website)
    fact = ((problems or [""])[0] or "").strip().rstrip(".")
    if sit in ("dead", "issues") and not fact:
        sit = "none" if not website else sit
        fact = "заметил несколько недочётов" if website else ""
    opts = _variants(sit, clean_name(company), _host(website), fact)
    k = seed % len(opts)                          # round-robin by id: variants stay balanced for the A/B analysis
    order = [(k + j) % len(opts) for j in range(len(opts))]
    last = ""
    for i in order:                               # first variant (in seeded order) that fits the lint rules
        try:
            return f"{sit}/{'EFGH'[i]}", lint(opts[i])
        except ValueError as e:
            last = str(e)
    raise ValueError(f"no variant of '{sit}' passes lint for {company!r}: {last}")
