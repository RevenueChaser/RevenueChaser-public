"""The one resolver for the Fundamentals inputs a user can change (PR 2 of the A+B universe plan).

Before PR 2 the 7-A prefilter's floors were fixed in ``config``; now they are settings like Swing's (#384 SW-S4),
with the same defaults ($5, $250K), together with the board's type filter (``OPERATING_ONLY``). A default is read
from ``module_fundamentals/config.py`` at call time and never copied into the store; only a value a user saved lives
in ``board_settings``, and *Reset* deletes it. A store that cannot be read is the defaults, never an exception.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from types import SimpleNamespace

from revenuechaser.core import board_settings

from . import config

logger = logging.getLogger(__name__)

BOARD = "module_fundamentals"


@dataclass(frozen=True)
class Effective:
    """The inputs one run screens with (settings override, else config default)."""

    min_price: float
    min_dollar_volume: float
    operating_only: bool
    thresholds: dict = None               # the seven rule thresholds (``board_settings.FUND_THRESHOLDS``), None = config
    excluded_sectors: tuple = tuple(config.EXCLUDED_SECTORS)
    override_values: tuple = ()           # ((KEY, stored value), ...): what the ledger's model version hashes
    settings_unreadable: bool = False     # the saved settings could not be read; defaults are in use (#2176 L12)

    def prefilter_cfg(self) -> SimpleNamespace:
        """The ``cfg`` ``core.screen_common.prefilter`` reads (it knows only these two names)."""
        return SimpleNamespace(MIN_PRICE=self.min_price, MIN_DOLLAR_VOLUME=self.min_dollar_volume)


#: The saved keys a scan reads (live-funnel PR 4: the seven thresholds and the two sector cuts joined the floors).
_READ = ("MIN_PRICE", "MIN_DOLLAR_VOLUME", "OPERATING_ONLY", *board_settings.FUND_THRESHOLD_KEYS,
         *board_settings.FUND_SECTOR_CUTS)


def _stored() -> dict:
    try:
        return board_settings.values(BOARD)
    except Exception as exc:  # noqa: BLE001 - a store read that fails is the defaults, never a failed scan
        logger.warning("fundamentals: board settings unreadable (%s); using defaults", exc)
        return {"unreadable": True}


def effective() -> Effective:
    vals = _stored()
    v = vals.get("values") or {}
    over = vals.get("overridden") or ()
    return Effective(
        min_price=float(v.get("MIN_PRICE", config.MIN_PRICE)),
        min_dollar_volume=float(v.get("MIN_DOLLAR_VOLUME", config.MIN_DOLLAR_VOLUME)),
        operating_only=bool(int(v.get("OPERATING_ONLY", config.OPERATING_ONLY))),
        thresholds={k: float(v.get(k, getattr(config, k))) for k in board_settings.FUND_THRESHOLD_KEYS},
        excluded_sectors=excluded_sectors(v),
        # Only the keys this scan reads move the model version.
        override_values=tuple((k, v[k]) for k in over if k in v and k in _READ),
        settings_unreadable=bool(vals.get("unreadable")),
    )


def excluded_sectors(v: dict) -> tuple:
    """The sectors the scan drops: a cut's saved 0/1, else whether ``config.EXCLUDED_SECTORS`` names its sector."""
    return tuple(sector for key, sector in board_settings.FUND_SECTOR_CUTS.items()
                 if int(v.get(key, sector in config.EXCLUDED_SECTORS)))


def stored_overrides() -> dict:
    """Only the keys a user overrode (never a default): what the forecast ledger's model version hashes."""
    return dict(effective().override_values)
