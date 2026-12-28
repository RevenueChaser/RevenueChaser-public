"""Which board each scheduled job feeds (``GET /api/activity/boards``), read by the Grafana boards ``rc-activity`` and
``rc-logs`` (home-server homeops), which group RevenueChaser's jobs and their run logs by board (avo, 10 Nov 2026:
"RC activity yi dashboardlara gore ayirsan daha kolay olur"). Settings' Fetch/Health tab frames both.

The Activity page that used to frame them (``/view/activity``) was closed on 11 Nov 2026 (avo: "activity yi kapatmak
istiyorum"): its Add box went to Settings' watch-list cards, and the address redirects to Settings.

``job_boards`` is worked out from the code (once a process: the code and the registry do not change under a running
dashboard), so a new board or job lands in place with no list to keep:
a scheduled job feeds a board when a table it writes (``AutomationEntry.tables_written``) is named in that board's
code. Settings reads every table, so it is left out; a job that feeds no board, or writes no table, is ``System``
unless ``BY_NAME`` places it.
"""
from __future__ import annotations

import functools
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYSTEM = "System"
#: A job that plainly serves one board, whatever table it writes.
BY_NAME = {"RC-SPX-Gamma-Fetch": "module_spx_gamma", "RC-ValueChain-Sync": "module_value_chain",
           # the four boards' own nightly Fetch (17 Nov 2026): each queues its board's Fetch in the dashboard and writes
           # no table itself, so the table rule put all four under System (avo, the same day, on the Grafana Jobs
           # list: "use sub groups according to revenue chaser organization and order of the dashboards")
           "RC-Fetch-AsymmetricGrowth": "module_asymmetric_growth", "RC-Fetch-Swing": "module_swing_potential",
           "RC-Fetch-Fundamentals": "module_fundamentals", "RC-Fetch-Co-movement": "module_comovement",
           "RC-Fetch-SectorRotation": "module_sector_rotation", "RC-Fetch-EarningsRadar": "module_earnings_radar",
           "RC-Record-EarningsRadar": "module_earnings_radar",
           # the News board's hourly Fetch (#1836): Welcome reads news_events too, but the job is the News board's
           "RC-News-Fetch-Hourly": "module_news"}
#: The builder, the backup and the checks: they serve every board, so they are System, whatever they write.
SYSTEM_JOBS = frozenset({"RC-Build", "RC-Store-Fetch", "RC-Backup-Weekly", "RC-Backup-Watchlists-Daily", "RC-IBKR-Login-Check",
                         "RC-SEC-Read"})
#: Settings reads every table, so naming it would put every job under it.
NOT_A_FEED = frozenset({"module_settings"})


@functools.lru_cache(maxsize=1)
def _board_code() -> dict[str, str]:
    """Each board's own code (tests left out), keyed by its tab key. Read once a process: the code does not change
    under a running dashboard."""
    from revenuechaser.app import dashboard
    out = {}
    for t in dashboard.TABS:
        key = t.get("key") or ""
        folder = ROOT / key
        if t.get("type") == "tab" and key.startswith("module_") and key not in NOT_A_FEED and folder.is_dir():
            out[key] = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in sorted(folder.rglob("*.py"))
                                 if "tests" not in p.parts)
    return out


#: The table rule's answer per job, for the code and registry it was worked out on: the regex pass over every board's
#: code took 0.5 s a call, and homeops asks twice a Grafana Jobs draw (avo, 12 Dec 2026, "ne kadar kazanirsak").
_FEEDS: list = [None, None, {}]


def job_boards() -> dict:
    """``{"boards": [{"key", "label", "jobs": [registry names]}], "jobs": {name: {"unit", "label", "boards"}}}``
    in menu order, ``System`` last. A job is listed under every board it feeds."""
    from revenuechaser.app import dashboard
    from revenuechaser.core import automations
    code = _board_code()
    if _FEEDS[0] is not code or _FEEDS[1] is not automations.REGISTRY:   # a test's own code or registry: worked anew
        _FEEDS[:] = [code, automations.REGISTRY, {}]
    memo = _FEEDS[2]
    labels = {t["key"]: t["label"] for t in dashboard.TABS if t.get("type") == "tab"}
    jobs, by_board = {}, {k: [] for k in code}
    by_board[SYSTEM] = []
    for e in automations.REGISTRY:
        if e.name in SYSTEM_JOBS:
            feeds = []
        elif e.name in BY_NAME:
            feeds = [BY_NAME[e.name]]
        else:
            key = (e.name, tuple(e.tables_written))
            if key not in memo:
                names = [re.compile(rf"""['"\s.]{re.escape(t)}['"\s]""") for t in e.tables_written]
                memo[key] = [k for k, src in code.items() if any(n.search(src) for n in names)]
            feeds = list(memo[key])
        for k in feeds or [SYSTEM]:
            by_board[k].append(e.name)
        jobs[e.name] = {"unit": e.unit, "label": e.label, "boards": feeds or [SYSTEM]}
    boards = [{"key": k, "label": labels.get(k, k), "jobs": v} for k, v in by_board.items() if v and k != SYSTEM]
    boards.append({"key": SYSTEM, "label": SYSTEM, "jobs": by_board[SYSTEM]})
    return {"boards": boards, "jobs": jobs}
