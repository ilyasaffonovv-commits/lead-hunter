"""Where bulk data lives (harvest, audits, draft queues, opt-out list).

Data goes to leads/auto inside the project. Set the environment variable LEAD_DATA_DIR to store it somewhere else.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FALLBACK = ROOT / "leads" / "auto"


def on_d_drive() -> bool:
    """Kept for compatibility. Always False: there is no special drive any more."""
    return False


def data_dir() -> Path:
    override = os.environ.get("LEAD_DATA_DIR")
    d = Path(override) if override else FALLBACK
    d.mkdir(parents=True, exist_ok=True)
    return d


def describe() -> str:
    d = data_dir()
    if os.environ.get("LEAD_DATA_DIR"):
        return f"{d} (LEAD_DATA_DIR)"
    return str(d)
