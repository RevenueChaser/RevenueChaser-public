"""What the Relatedness board writes for v2 beside its rows and peers (claude-coordinator ``repos/revenuechaser/
board_relatedness/plans/2026-12-23_2135_claude-a_v2-relatedness-board-plan.md``, PR A): the ``rel-head`` part, which is
everything v1's page shows around the rows, as plain text.
"""
from __future__ import annotations

from revenuechaser.core.html_safe import plain
from revenuechaser.module_comovement import config as comov_config
from revenuechaser.module_relatedness import config, report

HEAD_PART = "rel-head"
#: Bump it when a key changes its meaning.
HEAD_VERSION = 1


def head_part(payload: dict) -> dict[str, dict]:
    payload = payload or {}
    head = {
        "head_version": HEAD_VERSION,
        "tiles": report.summary_tiles(payload),
        "sync_text": report.sync_text(payload),
        "sub": report.SUB,
        "help": plain(report.help_body(payload)),
        # "blend" on the embeddings, else "tags": how the scores of this run were made.
        "method": "blend" if payload.get("similarity") == "embedding" else "tags",
        "writer": writer if (writer := report.run_writer(payload)) != "/" else None,     # "/" is a run without one
        "visible_peers": int(config.VISIBLE_PEERS),
        "top_peers": int(config.TOP_PEERS),
        # The horizon ``beyond_spy`` of a peer is measured at.
        "beyond_h": int(comov_config.DEFAULT_HORIZON),
        "filters": report.board_filters(),
    }
    # The "Data incomplete." banner; a run that recorded no calls has none.
    if health := payload.get("provider_health"):
        head["provider_health"] = {k: health.get(k) for k in ("provider", "calls", "failed", "auth_error")}
        head["provider_health"]["failures"] = (health.get("failures") or [])[:1]    # the banner names one
    return {HEAD_PART: head}
