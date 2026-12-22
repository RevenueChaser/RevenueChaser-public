"""``python -m revenuechaser.v2.live``: the ``life-rc-live-ingest`` unit (#1763). One process, one Gateway connection.

A lost Gateway is the ingest's own business (it backs off and reconnects). A lost Redis ends the process: without it
there is nowhere to write, and systemd starts it again.
"""
from __future__ import annotations

import os
import time

import redis

from revenuechaser.core import ibkr_login
from revenuechaser.v2.live.ibkr import POLL_WINDOW_S, IbkrSource
from revenuechaser.v2.live.ingest import Ingest
from revenuechaser.v2.live.wants import Wants


def main() -> None:
    r = redis.Redis.from_url(os.environ["RC_REDIS_URL"], decode_responses=True, socket_timeout=5.0,
                             socket_connect_timeout=5.0)
    wants = Wants(r)
    ingest = Ingest(IbkrSource(*ibkr_login.target()), r, wants, charts=lambda: wants.opened)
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
