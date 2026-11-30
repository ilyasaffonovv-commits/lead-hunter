"""Short first-message generator. One human sentence + greeting. Rule-linted."""
from __future__ import annotations

from .profile import filled

import random

# category -> natural noun for the business ("сайт для <X>")
_NOUN = {
    "детейлинг": "детейлинг-центра", "барбершоп": "барбершопа", "стоматология": "клиники",
    "косметология": "клиники", "салон красоты": "салона", "металлоконструкции": "компании",
    "натяжные потолки": "вашей компании", "мебель": "мастерской", "кухни": "производства",
    "столярка": "мастерской", "типография": "типографии", "автосервис": "автосервиса",
    "цветы": "цветочной студии", "торты": "кондитерской", "кондитерская": "кондитерской",
    "ремонт": "компании", "клининг": "компании", "окна": "компании",
}

_HAS_SITE = ("weak_landing", "dead_link", "outdated")

BANNED = ["ужасн", "теряете клиент", "300%", "лучший разработчик", "бесплатн", "гаранти",
          "уже сделал", "уже что-то сделал", "современны", "seo", "конверси", "отзыв", "филиал"]


def _noun_for(category: str) -> str:
    c = (category or "").lower()
    for k, v in _NOUN.items():
        if k in c:
            return v
    return "вашей компании"


@filled
def make_first_message(*, company_name: str, category: str, website_status: str) -> str:
    noun = _noun_for(category)
    opt = " Если неактуально, просто напишите, не буду беспокоить."
    if website_status in _HAS_SITE:
        variants = [
            "Здравствуйте! Меня зовут [ИМЯ], я делаю сайты. Посмотрел ваш сайт, его можно сделать удобнее и "
            "понятнее для клиентов. Могу показать, как это выглядит, интересно?" + opt,
            f"Добрый день! Я [ИМЯ], занимаюсь сайтами. Заглянул на сайт {noun} и вижу, что его можно освежить. "
            "Расскажу, что бы я поменял, если интересно." + opt,
        ]
    elif website_status == "unknown":
        variants = [
            "Здравствуйте! Меня зовут [ИМЯ], я делаю сайты. Не нашёл у вас нормального сайта. Если он нужен, "
            "могу сделать простой и понятный, расскажу подробнее." + opt,
            f"Добрый день! Я [ИМЯ], делаю сайты для бизнеса. Увидел вашу компанию и подумал, что сайт {noun} "
            "мог бы приводить клиентов. Показать пример?" + opt,
        ]
    else:
        variants = [
            f"Здравствуйте! Меня зовут [ИМЯ], я делаю сайты. Не нашёл сайта {noun}, а он помогает, чтобы клиенты "
            "находили вас сами. Могу показать, как это выглядит, интересно?" + opt,
            "Добрый день! Я [ИМЯ], занимаюсь сайтами. Увидел вашу компанию и подумал, что людям было бы "
            "удобнее, если бы у вас был свой сайт с ценами и контактами. Показать пример?" + opt,
            f"Здравствуйте! [ИМЯ], делаю сайты. У {noun} пока нет своего сайта, я могу сделать простой, "
            "с вашими услугами и кнопкой WhatsApp. Расскажу подробнее, если интересно." + opt,
        ]
    return lint(random.choice(variants))


def lint(msg: str) -> str:
    low = msg.lower()
    for b in BANNED:
        if b in low:
            raise ValueError(f"message contains banned phrase: {b!r} -> {msg!r}")
    if len(msg) > 320:
        raise ValueError(f"message too long ({len(msg)} chars): {msg!r}")
    # 2026-10-15: owner switched to "name + real problem + offer + question" style; dots inside domains count too
    if msg.count("?") > 1:
        raise ValueError(f"message asks more than one question: {msg!r}")
    if msg.count(".") + msg.count("?") + msg.count("!") > 7:
        raise ValueError(f"message has too many sentences: {msg!r}")
    return msg


def email_version(first_message: str, *, from_name: str, physical_address: str,
                  unsubscribe_mailto: str) -> tuple[str, str]:
    """Returns (subject, body) — compliant B2B cold email wrapper of the same short ask."""
    subject = "Сайт для вашей компании?"
    body = (
        f"{first_message}\n\n"
        f"Я занимаюсь разработкой сайтов для бизнеса.\n"
        f"Если тема неактуальна — просто ответьте «нет», больше писать не буду.\n\n"
        f"— {from_name}\n"
        f"{physical_address}\n"
        f"Отписаться: отправьте письмо на {unsubscribe_mailto} со словом STOP.\n"
    )
    return subject, body
