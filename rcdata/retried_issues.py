"""Close a dataset's ``ctx.issue`` rows when a later run asked the same key again and it answered (#1423 G-13).

``RunContext.issue`` only ever adds a ``build_issues`` row, so a failure that a later run retried and got past
stayed open for ever: measured 6 Dec 2026 on dell-micro, 78 open rows whose key the next due run asks again
(``alphavantage/earnings_transcripts`` 37, ``sec/filings`` ``headers_missing`` 26, ``yfinance/estimates`` 5,
``alphavantage/earnings`` 3, ``alpaca/bars`` 2, and UW's ``far_contracts`` 5, which UW's end left unasked).
``uw/spot_expiry_strike`` closes its own this way since #1701; this is the same book for any dataset.

A run says which keys it **asked** (``tried``) and reports through ``issue`` instead of ``ctx.issue``; where its
fetch finished, ``resolve`` makes the open rows of the dataset's retried kinds what this run found, for the keys it
asked only. A key the run did not ask keeps its rows (a run cut short by a day cap, a ticker out of scope), and a
key it asked and that failed again stays open with all its rows. A run that failed before ``resolve`` closes
nothing. The book lives in ``ctx.pending``, so it ends with its run and no other run can read it.

Why here and not in ``rcdata/build``: ``base.py`` is one of ``dirty.SHARED_FILES``, so a change to it forces a whole
build of every store (#1694, reverted by #1697). This module lies outside the build package's import walk
(``dirty.code_files``), so neither it nor a later change to it restates any table: closing a row changes no data.
"""
from __future__ import annotations

from collections.abc import Callable

from . import ops

#: ``ctx.pending``'s key of the run's book: the keys it asked and the rows it reported, until its ``resolve``.
_BOOK = "_retried_issues"


def _book(ctx) -> tuple[set[str], list[tuple[str, str | None, str | None]]]:
    return ctx.pending.setdefault(_BOOK, (set(), []))


def tried(ctx, key: str) -> None:
    """Say the run asked ``key`` (a ticker, a ``"<ticker> <quarter>"``, a CIK) and got an answer or a failure."""
    _book(ctx)[0].add(str(key))


def issue(ctx, kind: str, key: str | None, detail: str | None) -> None:
    """``ctx.issue``, and remember the row for this run's ``resolve``."""
    ctx.issue(kind, key, detail)
    _book(ctx)[1].append((kind, key, detail))


def resolve(ctx, dataset: str, kinds: tuple[str, ...],
            scope: Callable[[str], str] = lambda key: key) -> tuple[int, int]:
    """Resolve the open rows of ``dataset``'s ``kinds`` whose key this run asked and did not report again.

    ``scope`` maps a row's key to the key ``tried`` was told (``sec/filings``: ``"<cik>:<accession>"`` -> the CIK,
    because the run reads a company's newest release, which may be a newer filing than the one that failed).
    Returns ``sync_issues``' ``(added, resolved)``; ``(0, 0)`` when the run asked nothing."""
    asked, found = ctx.pending.pop(_BOOK, (set(), []))
    if not asked:
        return 0, 0
    found = [r for r in found if r[0] in kinds]
    return ops.sync_issues(dataset, kinds, found, run_id=ctx.run_id,
                           keep=lambda kind, key: key is None or scope(key) not in asked)
