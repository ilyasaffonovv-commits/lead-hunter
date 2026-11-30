"""Reply classification (heuristic). Shared by run.py reply and inbox import."""
from __future__ import annotations

import re

TYPES = ("INTERESTED", "MAYBE", "ASKING_PRICE", "ASKING_DETAILS",
         "NOT_INTERESTED", "BOT_REPLY", "WRONG_CONTACT")

_RX = [
    ("WRONG_CONTACT", r"\b(не туда|ошиблись номером|это не |вы ошиблись|неверный номер)\b"),
    ("BOT_REPLY", r"(спасибо за (обращение|сообщение)|ваше сообщение получено|ответим в ближайшее|"
                  r"работаем с \d|автоответ|это бот|режим работы|часы работы|график работы)"),
    ("NOT_INTERESTED", r"(не нужно|не интересно|не актуально|нет,?\s|не требуется|уже есть сайт|"
                       r"есть уже|не рассматриваем|спасибо,?\s*не|не надо|отпишитесь|не пишите)"),
    ("ASKING_PRICE", r"(скольк|сколько стоит|цена|стоимость|прайс|по деньгам|бюджет|расценки|"
                     r"во сколько обойдётся|почём)"),
    ("ASKING_DETAILS", r"(что.{0,8}предлага|подробн|расскаж|как.{0,6}работа|какие условия|"
                       r"что входит|примеры работ|портфолио|кейс|а что за|что именно|что за услуг)"),
    ("INTERESTED", r"(да,?\s|интересно|рассматрива|давайте|обсудим|хотел[аи]? бы|нужен сайт|"
                   r"актуально|заинтересован|расскажите подробнее|можно подробнее|напишите|звоните)"),
]


def classify(text: str) -> str:
    low = " " + (text or "").lower().strip() + " "
    if not low.strip():
        return "MAYBE"
    for label, rx in _RX:
        if re.search(rx, low):
            # "да, но сколько стоит" -> ASKING_PRICE wins over INTERESTED (handled by order)
            return label
    return "MAYBE"
