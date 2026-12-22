"""``python -m revenuechaser.v2.live``: the ``life-rc-live-ingest`` unit (#1763). One process, one Gateway connection.

A lost Gateway is the ingest's own business (it backs off and reconnects). A lost Redis ends the process: without it
there is nowhere to write, and systemd starts it again.
"""
from __future__ import annotations

import os
import time
from datetime import time as dtime

import redis

from revenuechaser.core import calendar, ibkr_login
from revenuechaser.v2.live.flow import OptionFlow
from revenuechaser.v2.live.ibkr import POLL_WINDOW_S, IbkrSource
from revenuechaser.v2.live.ingest import MAX_LINES, Ingest
from revenuechaser.v2.live.wants import Wants


EVENING_FROM, EVENING_LINES = dtime(16, 14), 5


def lines() -> int:
    """90, and 5 on a trading day's evening in New York: the nightly option jobs take up to 90 of IBKR's 100 lines
    from 16:15 (``rcdata/build/options/ibkr_far_contracts.py``, ``ibkr_spx_chain.py``), and a refused batch stops the
    SPX run, whose evening cannot be read again."""
    now = calendar.now_ny()
    return EVENING_LINES if calendar.is_trading_day(now.date()) and now.time() >= EVENING_FROM else MAX_LINES


def options_open() -> bool:
    now = calendar.now_ny()
    return calendar.is_trading_day(now.date()) and dtime(9, 30) <= now.time() < EVENING_FROM


def main() -> None:
    r = redis.Redis.from_url(os.environ["RC_REDIS_URL"], decode_responses=True, socket_timeout=5.0,
                             socket_connect_timeout=5.0)
    wants = Wants(r)
    ingest = Ingest(IbkrSource(*ibkr_login.target()), r, wants, charts=lambda: wants.opened, cap=lines,
                    flow=OptionFlow(lambda: wants.flow, options_open, calendar.today_ny))
    said = None
    while True:
        started = time.monotonic()
        ingest.step(time.time())
        if (now_says := (ingest.state, ingest.last_error)) != said:
            said = now_says
            print(f"live ingest: feed {ingest.state}, {len(ingest.subscribed)} lines, {ingest.last_error or 'ok'}", flush=True)
        # A connected poll takes its window; while the Gateway is away the step returns at once.
        time.sleep(max(0.0, POLL_WINDOW_S - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
