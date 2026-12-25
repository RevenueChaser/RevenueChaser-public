"""``python -m revenuechaser.v2.live``: the ``life-rc-live-ingest`` unit (#1763). One process, one Gateway connection.

A lost Gateway is the ingest's own business (it backs off and reconnects). A lost Redis ends the process: without it
there is nowhere to write, and systemd starts it again.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import timedelta

import redis

from revenuechaser.core import calendar, ibkr_login
from revenuechaser.v2.live.alerts import PriceAlerts
from revenuechaser.v2.live.flow import OptionFlow
from revenuechaser.v2.live.ibkr import POLL_WINDOW_S, IbkrSource
from revenuechaser.v2.live.ingest import Ingest
from revenuechaser.v2.live.wants import Wants


def options_open() -> bool:
    """09:30 New York to a quarter past the close (16:15, 13:15 on a half day): some ETF options trade until then."""
    now = calendar.now_ny()
    return (calendar.is_trading_day(now.date()) and now.time() >= calendar.SESSION_OPEN
            and now < calendar.market_close(now.date()) + timedelta(minutes=15))


def main() -> None:
    r = redis.Redis.from_url(os.environ["RC_REDIS_URL"], decode_responses=True, socket_timeout=5.0,
                             socket_connect_timeout=5.0)
    wants = Wants(r)
    alerts = PriceAlerts(r)
    threading.Thread(target=alerts.run, name="alerts", daemon=True).start()
    ingest = Ingest(IbkrSource(*ibkr_login.target()), r, wants, charts=lambda: wants.opened,
                    flow=OptionFlow(lambda: wants.flow, options_open, calendar.today_ny), alerts=alerts)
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
