"""Backtest board (#2325): avo writes a rule and tries it on the years 1998 to 2016.

It reads one price file made for it (``panel.py``) and no need of the catalog: the daily prices of closed years, dead
companies included, are a study's input and not something a board serves.
"""
from __future__ import annotations

READS = ()
