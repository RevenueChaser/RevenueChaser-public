"""Build and write the v2 VIX board artifact from the stored VIX chain (no network calls).

Reads the newest two sessions of ``vix_chain_expiry_strike`` and the front-expiry history through ``rcdata.read``,
and the newest session's closing quotes from the chain's own Parquet (they are not served), turns them into the board
payload (``module_vix/report.py``), and writes the placeholder HTML, its K10 payload file and its v2 envelope through
``core.reporting_common.write_board``. The v2 door and the Android app render the real board from the envelope; the
HTML only says where to open it. An empty table still writes an empty payload board.
"""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from revenuechaser.app import runners
from revenuechaser.core import reporting_common, v2_envelope
from revenuechaser.rcdata import read

from . import report

PLACEHOLDER_SENTENCE = "The VIX board is a v2 board: open it on the v2 door."


def placeholder_html() -> str:
    """The minimal page the v1 dashboard serves: a signpost to the v2 door, with no embedded data."""
    return (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        "<title>VIX</title>\n"
        "</head>\n"
        "<body>\n"
        f"<p>{PLACEHOLDER_SENTENCE}</p>\n"
        "</body>\n"
        "</html>\n"
    )


def closing_quotes(session) -> list[dict]:
    """The session's contracts with their closing quotes. Imported here: ``rcdata.build`` loads every dataset."""
    from revenuechaser.rcdata.build.options import thetadata_vix_chain
    return thetadata_vix_chain.closing_quotes(session)


def run() -> Path:
    """Read the stored VIX chain, build the payload and write the board; returns the HTML artifact path."""
    sessions = read.vix_sessions(2)
    session = sessions[0] if sessions else None
    prior = sessions[1] if len(sessions) > 1 else None
    session_rows = read.vix_chain_expiry_strike(session) if session is not None else []
    prior_rows = read.vix_chain_expiry_strike(prior) if prior is not None else []
    history_rows = (read.vix_front_history(session - timedelta(days=report.HISTORY_DAYS))
                    if session is not None else [])
    quotes = closing_quotes(session) if session is not None else []
    payload = report.board_payload(session_rows, prior_rows, history_rows, sessions, quotes)
    return reporting_common.write_board(runners.VIX_LATEST, placeholder_html(), payload, board="module_vix",
                                        renderer=v2_envelope.BESPOKE, asof=session)


if __name__ == "__main__":
    print(run())
