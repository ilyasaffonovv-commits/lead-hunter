"""Your name and prices for the message texts.

The texts contain the placeholders [ИМЯ] and "лендинг от XX ₸, сайт от YY ₸". If config.yaml has

    profile:
      name: "Anna"
      prices: "лендинг от 150 000 ₸, сайт от 300 000 ₸"

they are replaced when a message is built. Without a profile the texts stay as they are.
"""
from __future__ import annotations

import functools

NAME_PLACEHOLDER = "[ИМЯ]"
PRICES_PLACEHOLDER = "лендинг от XX ₸, сайт от YY ₸"


def _profile() -> dict:
    try:
        from . import config as configmod
        return (configmod.load().raw or {}).get("profile") or {}
    except Exception:
        return {}


def fill(text: str, prof: dict | None = None) -> str:
    prof = _profile() if prof is None else prof
    name = str(prof.get("name") or "").strip()
    prices = str(prof.get("prices") or "").strip()
    if name:
        text = text.replace(NAME_PLACEHOLDER, name)
    if prices:
        text = text.replace(PRICES_PLACEHOLDER, prices)
    return text


def filled(fn):
    """Decorator: substitute the profile in a str or in the last str of a tuple the function returns."""
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        res = fn(*a, **kw)
        if isinstance(res, str):
            return fill(res)
        if isinstance(res, tuple) and res and isinstance(res[-1], str):
            return res[:-1] + (fill(res[-1]),)
        return res
    return wrapper
