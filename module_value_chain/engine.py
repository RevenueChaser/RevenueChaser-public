"""Value Chain engine — corpus -> mentions -> edges, plus 2-hop.

On the layer the corpus is the SEC form reader's (#841): ``sec/forms`` cuts every stored annual report once and
this board reads ``filing_section``'s business row, so a Fetch downloads and slices nothing. Off the layer the
old path stands: Fetch pulls the latest 10-K/20-F per issuer and slices Item 1/4 into ``chain_filings``. The
model-only (``no_fetch``) path reads the cached corpus and never touches the network either way. Edges are
persisted so a Refresh re-renders with zero network.

The company profile an edge can come from is the SEC reading service's ``company.profile`` answer since #894
step 4 (``_service_profiles``), read by CIK through ``rcdata.read.sec_reads``. It used to be the Relatedness
board's own ``relatedness_profiles.profile_json``, so a profile reached this board only once that board had
imported it; the service owns every SEC model read now, and this board is one of its readers. The share a profile states
is not shown: a profile's customer carries the share two sources agree on, or none (#2928, ``_with_shares``).
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from revenuechaser.core import rawstore
from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import opens  # #566: pooled reads count for this run
from revenuechaser.rcdata import sec_forms_label
from revenuechaser.rcdata import sec_profile

from . import aliases
from . import config
from . import edgar_text
from . import edge_quotes
from . import health as health_mod
from . import precision as precision_mod
from . import splitter

logger = logging.getLogger(__name__)

_TABLE = "chain_filings"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# Everything the board and the cache check need; ``item_text`` (~50 KB per issuer) is not.
_LIGHT_COLUMNS = ["ticker", "form", "filed", "quality", "primary_doc"]


def _cached_filings() -> dict[str, dict]:
    return {r["ticker"]: r for r in rawstore.get_all(_TABLE, columns=["ticker"])}


# ── the corpus: the shared SEC layer, or chain_filings off it (plan 2026-11-11 F2) ──
def _reads_layer() -> bool:
    """The layer is the corpus once the SEC form reader has built too (#841): the board cuts no section of its own
    any more, it reads the one independent cut ``sec/forms`` serves.

    Two datasets have to be there, not one. ``reads_layer`` only asks for companyfacts, and the ticker -> CIK map
    (``read.fundamental_companies``) is the fundamentals layer's; the text is ``sec/forms``'. An unbuilt
    ``filing_section`` would let a Fetch replace every stored edge with none of the layer's, which is why this is
    a gate and not a preference.
    """
    from revenuechaser.core import fundamentals_layer
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata.build.sec_forms import forms
    # shortcut: a partly built sec/forms still counts; add a coverage floor if a partial first build ever happens.
    return fundamentals_layer.reads_layer() and ops.ever_built(forms.NAME)


def _default_tickers() -> list[str]:
    if config.USE_SHARED_UNIVERSE:
        from revenuechaser.core.universe import BOARD_OPERATING_ONLY, classification_universe
        return classification_universe(operating_only=BOARD_OPERATING_ONLY["module_value_chain"],
                                       board="value_chain")
    return list(config.SEED)


# Companies one layer read holds at once (memory guard). 50, not the 200 of the ``filing_item`` days: ``ours-2``
# stores a business section whole, so one is p50 55 KB and up to 489 KB (#841's measurement), where the capped cut
# was at most 200 KB.
_LAYER_BATCH = 50


def _layer_filings(tickers: list[str] | None = None, text: bool = False):
    """Batches of ``chain_filings``-shaped rows from the SEC form reader: per ticker the newest annual report's
    business section ``sec/forms`` serves (``read.form_business``, ``filing_section``). A ticker without a document
    is absent. ``text`` adds ``item_text``.

    Since #841 this is the one cut the board reads, and it is nobody's copy: the board asked ``sec/filings`` for
    ``filing_item`` until now, which is a second cut of the same documents by the same rule. ``primary_doc`` is the
    row's ``document``, which for a 40-F can be the AIF exhibit rather than the primary document - the exhibit is
    where that form's business section is, and the newest document of the newest filing is what the reader serves.
    A row cut with another ``rules_version`` than ``sec/forms`` writes now (``sec_forms_label.forms_rows_version``) is
    read and logged, not dropped: the
    board has lived with a version pin ahead of its stored text before (``splitter``'s docstring), and dropping
    rows would empty the corpus instead of showing it.
    """
    from revenuechaser.rcdata import read
    tickers = _default_tickers() if tickers is None else tickers
    by_cik: dict[str, list[str]] = {}
    for c in read.fundamental_companies(tickers):
        if c.get("cik"):
            by_cik.setdefault(read._cik(c["cik"]), []).append(str(c["ticker"]).upper())
    ciks = sorted(by_cik)
    off_version: dict[str, int] = {}
    for i in range(0, len(ciks), _LAYER_BATCH):
        batch = []
        for d in read.form_business(ciks[i:i + _LAYER_BATCH], text=text):
            version = str(d.get("rules_version") or "")
            if version != sec_forms_label.forms_rows_version():
                off_version[version] = off_version.get(version, 0) + 1
            row = {"cik": read._cik(d["cik"]), "form": d.get("form"), "filed": str(d.get("filing_date") or ""),
                   "accession": d.get("accession"), "primary_doc": d.get("document"),
                   "quality": d.get("quality"),
                   # The period the filing reports on (``filing_section.report_date``, the SEC's reportDate): G-E's "FY<year>",
                   # plan v31 step 1(h).
                   "period_end": str(d.get("report_date") or "")}
            if text:
                row["item_text"] = d.get("text") or ""
            batch.extend({"ticker": t, **row} for t in by_cik.get(row["cik"], []))
        yield batch
    if off_version:
        logger.warning("value_chain: %s business sections are cut with %s, not %s; the board reads them as they are",
                       sum(off_version.values()),
                       ", ".join(f"{v or 'no version'} ({n})" for v, n in sorted(off_version.items())),
                       sec_forms_label.forms_rows_version())


def _corpus_batches():
    """The filings ``build_edges`` reads, in batches: the form reader's when the board reads the layer (#841), else
    ``chain_filings``."""
    if _reads_layer():
        yield from _layer_filings(text=True)
    else:
        yield rawstore.get_all(_TABLE)


def _board_filings_rows() -> list[dict]:
    """The board's filing list without the text, from the same corpus ``build_edges`` reads."""
    if _reads_layer():
        return [r for batch in _layer_filings() for r in batch]
    return rawstore.get_all(_TABLE, columns=_LIGHT_COLUMNS)


# ── the one write path for chain_filings (#116 C6) ──────────────────────────
_DB = rawstore.MANIFEST[_TABLE]["db"]   # chain_filings and chain_meta share it
# A slice is replaced only by one of the same rank or better. ``overrun`` still
# holds all of Item 1, and ``capped`` its start (cut only at the cap), so both
# are protected too; ``short`` and ``missing`` rank 0.
_RANK = {"ok": 2, "overrun": 1, "capped": 1}


def store_slices(rows: list[dict]) -> tuple[int, int]:
    """Write sliced filings; return ``(written, kept)``.

    A stored slice is never replaced by a worse one (``ok`` > ``overrun`` /
    ``capped`` > ``short`` / ``missing``), whatever the caller (sync, ``fetch_corpus``,
    ``force``); between two of the same rank the new filing wins. The stored quality is read and
    the rows written in one transaction. A written row clears its ``miss:`` key.
    """
    if not rows:
        return 0, 0
    tickers = [r["ticker"] for r in rows]

    def _write(tx):
        tx.ensure_table(_TABLE)
        tx.ensure_table("chain_meta")
        marks = ", ".join("?" * len(tickers))
        stored = {t: (q, acc) for t, q, acc in tx.execute(
            f"SELECT ticker, quality, accession FROM {_TABLE} WHERE ticker IN ({marks})",
            tickers).fetchall()}
        write, kept = [], []
        for r in rows:
            old_q, old_acc = stored.get(r["ticker"], (None, None))
            if _RANK.get(splitter.base(r.get("quality")), 0) < _RANK.get(splitter.base(old_q), 0):
                kept.append((r, old_q, old_acc))
            else:
                write.append(r)
        tx.write_rows(_TABLE, write)
        if write:
            keys = [_MISS_PREFIX + r["ticker"] for r in write]
            tx.execute(f"DELETE FROM chain_meta WHERE key IN ({', '.join('?' * len(keys))})", keys)
        return write, kept

    write, kept = rawstore.atomic(_write, db=_DB)
    for r, old_q, old_acc in kept:
        logger.warning("value_chain %s: kept %s slice %s; new %s is %s",
                       r["ticker"], old_q, old_acc, r.get("accession"), r.get("quality"))
    return len(write), len(kept)


# ── recorded misses (#116 C26): chain_meta ``miss:<TICKER>`` keys ───────────
# Only a CIK with no usable annual filing is recorded; a missing CIK costs no
# request (the CIK map is local), so it is counted, never stored.
_MISS_PREFIX = "miss:"
MISS_NOTES = {"no_filing": "no 10-K / 20-F", "form_40f": "40-F, read from the SEC layer only"}


def _cik_str(cik) -> str:
    try:
        return str(int(cik))
    except (TypeError, ValueError):
        return str(cik or "")


def miss_row(ticker: str, reason: str, cik) -> dict:
    return {"key": _MISS_PREFIX + ticker.upper(), "value": json.dumps({
        "reason": reason, "note": MISS_NOTES.get(reason, reason),
        "cik": _cik_str(cik), "checked": _now()})}


def record_misses(rows: list[dict]) -> None:
    if rows:
        rawstore.ensure_table("chain_meta")
        now = time.time()
        rawstore.write_rows("chain_meta", [{**r, "fetched_at": now} for r in rows])


def stored_misses() -> dict[str, dict]:
    """``{ticker: {reason, note, cik, checked}}`` from ``chain_meta`` (read only)."""
    out: dict[str, dict] = {}
    for r in rawstore.get_all("chain_meta"):
        key = str(r.get("key") or "")
        if not key.startswith(_MISS_PREFIX):
            continue
        v = r.get("value")
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except ValueError:
                continue
        if isinstance(v, dict):
            out[key[len(_MISS_PREFIX):]] = v
    return out


def miss_is_current(miss: dict | None, cik, now: datetime | None = None) -> bool:
    """A recorded miss still holds: same CIK, checked less than MISS_RETRY_DAYS ago."""
    if not miss or _cik_str(miss.get("cik")) != _cik_str(cik):
        return False
    try:
        checked = datetime.fromisoformat(str(miss.get("checked")))
    except ValueError:
        return False
    if checked.tzinfo is None:
        checked = checked.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return now - checked < timedelta(days=config.MISS_RETRY_DAYS)


def corpus_miss_summary(tickers: list[str]) -> dict | None:
    """Recorded misses for ``tickers`` by reason, plus the no-CIK count (read only).

    Store reads only, no network: the CIK map comes from the spine (``_stored_ciks``), never through
    ``sec_edgar._cik_map`` (which fetches when empty).
    A ``miss:`` key is deleted only when a slice is written, so a ticker that left
    the universe keeps its key; only ``tickers`` are counted. ``due`` is the
    misses the next sync asks SEC about again (``not miss_is_current``).

    Unknown is not zero (F4): ``None`` when the store cannot be read, and
    ``no_cik`` is ``None`` when no CIK map is stored, so a missing map never
    reads as "every ticker has no CIK".
    """
    try:
        ciks = _stored_ciks()
        misses = stored_misses()
    except Exception:  # noqa: BLE001 - unreadable store reads as "unknown"
        return None
    out = {"recorded": 0, "no_filing": 0, "form_40f": 0, "due": 0,
           "no_cik": (sum(1 for t in tickers if t.upper() not in ciks) if ciks else None)}
    for t in tickers:
        miss = misses.get(t.upper())
        if not miss:
            continue
        out["recorded"] += 1
        reason = miss.get("reason")
        if reason in ("no_filing", "form_40f"):
            out[reason] += 1
        if not miss_is_current(miss, ciks.get(t.upper())):
            out["due"] += 1
    return out


def _stored_ciks() -> dict[str, str]:
    """The ticker -> CIK map of the spine (``rcdata.read.identity``), read only and never the network: no spine is
    "unknown" (``{}``), not a fetch. The old SEC exchange file rows (``sec_exchange_file`` / ``sec_company_tickers``
    in ``raw.duckdb``) were the source until #860 removed the old store."""
    from revenuechaser.rcdata import read
    try:
        rows = read.identity()
    except Exception:  # noqa: BLE001 - no spine file reads as no map
        return {}
    return {r["ticker"]: str(r["cik"]).strip().lstrip("0") or "0" for r in rows if r.get("ticker") and r.get("cik")}


def fetch_corpus(tickers: list[str] | None = None, no_fetch: bool = False,
                 limit: int | None = None, client=None, force: bool = False,
                 workers: int = 8) -> dict:
    """Fetch + slice filings for tickers with no cached row (cache-first).

    ``pending`` leaves out tickers with no CIK (``no_cik``) and recorded misses
    (``misses``). ``no_fetch`` computes it from reads only and writes nothing.
    """
    tickers = _default_tickers() if tickers is None else list(tickers)
    if _reads_layer():
        # The layer (rcdata sec/filings) is the corpus: nothing is downloaded into chain_filings (plan F2, F3).
        if limit is not None:
            tickers = tickers[:limit]
        have = {r["ticker"] for batch in _layer_filings(tickers) for r in batch}
        return {"requested": len(tickers), "cached": len(have), "pending": len(set(tickers) - have),
                "fetched": 0, "failed": 0, "no_cik": 0, "misses": 0, "no_fetch": no_fetch, "corpus": "layer"}
    have = {} if force else _cached_filings()
    todo = [t for t in tickers if t not in have]
    if limit is not None:
        todo = todo[:limit]
    misses = stored_misses()
    if no_fetch:
        ciks = _stored_ciks()
        # An empty map means "not loaded yet", not "no CIK anywhere".
        no_cik = [t for t in todo if ciks and not ciks.get(t.upper())]
        missed = [t for t in todo if t.upper() in misses and t not in no_cik]
        return {"requested": len(tickers), "cached": len(tickers) - len(todo),
                "pending": len(todo) - len(no_cik) - len(missed), "fetched": 0,
                "failed": 0, "no_cik": len(no_cik), "misses": len(missed), "no_fetch": True}
    if not todo:
        return {"requested": len(tickers), "cached": len(tickers),
                "pending": 0, "fetched": 0, "failed": 0, "no_cik": 0, "misses": 0,
                "no_fetch": False}

    cmap = sec_edgar._cik_map()
    now = datetime.now(timezone.utc)
    counts = {"failed": 0, "no_cik": 0, "known_miss": 0, "no_filing": 0, "form_40f": 0}
    pairs: list[tuple[str, str]] = []
    for t in todo:
        cik = (cmap.get(t.upper()) or {}).get("cik")
        if not cik:
            counts["no_cik"] += 1
            continue
        if not force and miss_is_current(misses.get(t.upper()), cik, now):
            counts["known_miss"] += 1
            continue
        pairs.append((t, cik))

    rows: list[dict] = []
    miss_rows: list[dict] = []
    if pairs:
        # Parallel fetch; sec_edgar._throttle is shared and lock-guarded, so the
        # aggregate request rate stays within SEC's 10 req/s regardless of workers.
        with ThreadPoolExecutor(max_workers=workers, **opens.pool_kwargs()) as ex:
            futs = {ex.submit(edgar_text.fetch_filing, t, cik, client): (t, cik)
                    for t, cik in pairs}
            for f in as_completed(futs):
                t, cik = futs[f]
                try:
                    res = f.result()
                except Exception as exc:  # noqa: BLE001 - per-ticker network failure
                    logger.warning("value_chain %s: %s", t, exc)
                    res = None
                if res and res.get("miss"):
                    counts[res["miss"]] = counts.get(res["miss"], 0) + 1
                    miss_rows.append(miss_row(t, res["miss"], cik))
                elif res and not res.get("error"):
                    rows.append(res)
                else:  # a network error is retried next run, never recorded
                    counts["failed"] += 1
    record_misses(miss_rows)
    written, kept = store_slices(rows)
    missed = counts["known_miss"] + counts["no_filing"] + counts["form_40f"]
    return {"requested": len(tickers), "cached": len(tickers) - len(todo),
            "pending": len(todo) - counts["no_cik"] - missed, "fetched": written,
            "kept": kept, **counts, "misses": missed, "no_fetch": False}


#: The ``source`` of a ``customer_share`` row from Compustat; the annual report's own rows say ``sec/filings``.
_COMPUSTAT = "wrds/segments"
#: ``(filer, ticker)`` where the customer's name means another company than the listed one (#3198): the Petco that charters
#: TEN's tankers is not the pet shop. Compustat's row goes; the filing's own name for the customer stays, without a ticker.
#: ``(filer, US_GOVERNMENT)`` where Compustat's government row is every government the filing speaks of (#3359): CLNE's 23% is
#: of "various government bodies", INLX's 35.76% is the Software segment's "government contracts, including K-12 education".
_NOT_THE_CUSTOMER = frozenset({("TEN", "WOOF"), ("CLNE", aliases.US_GOVERNMENT), ("INLX", aliases.US_GOVERNMENT)})
#: ``(filer, name as aliases.strict reads it)``: the company a filer's own short name stands for, where another filer's same
#: word is another company (#3359). HPK's 10-K defines "Delek" as DK Trading & Supply, LLC, a unit of Delek US (DK); Devon's
#: "Delek" is Delek Logistics (DKL), and a group in Israel has the name too, so it is no entry of ``aliases``.
_SHORT_NAME = {("HPK", "DELEK"): "DK"}


def _compustat_text(label: str, pct: float, period) -> str:
    return (f"Compustat customer data: {label} {pct:g}% of revenue (fiscal year ending {period}; customer sales over "
            "the SEC annual revenue)")


def _of_a_part(row: dict) -> bool:
    """A ``customer_share`` row whose share is of a segment's or another part of the filer's revenue (#3086)."""
    from revenuechaser.rcdata.read import PART_OF_REVENUE
    return row.get("benchmark") == PART_OF_REVENUE


def _xbrl_customer_edges(ticker: str, customers: list[dict], names: dict | None = None,
                         filed: str = "") -> list[dict]:
    """``customer`` edges from the filer's ``customer_share`` rows (the annual report's inline XBRL and Compustat, G6
    build plan PR 20): a major customer the alias list names, with its share of revenue. The filing's own row wins
    over Compustat's for the same customer, and the bigger share within one source (#2637).
    An anonymised customer ("Customer A") names no company and gives none.

    A customer the hand-kept alias list does not know is named by the spine (``names``, ``aliases.spine_names``;
    #400 WP5): VRTX's McKesson.

    A row whose year ended more than ``_COMPUSTAT_MAX_AGE`` before the filing states an older year's share: the link
    stays, the share goes, and the snippet still says which year it was (avo, 27 Dec 2026; #2995: SRRK to GILD 100 %
    was fiscal 2021's). So does the link of a customer whose only share is of a part of the filer's revenue (#3086: PPLI
    tags Google with 99 % of its Search segment); a share of the whole, Compustat's too, comes before it.

    A Compustat row says what kind of counterparty it names (``customer_type``, its ``ctype``), and only a
    ``COMPANY`` row is a company: a ``MARKET`` row is a market segment ("Financial Institutions", "Travel and
    leisure") and a ``GEOREG`` row a geography ("Orange", meaning the county), each of which is also the name of
    a listed issuer, and a ``GOVDOM`` row a government. A row with no type is an annual report's own XBRL member
    (``source = 'sec/filings'``), which names a company by construction (#1145).

    ``filed`` is the corpus filing's date, the same date a profile edge of that filing carries (#2410, #2261 F1):
    a Compustat row has no document date, and its period end, which can be years old, is no filing date. The
    period stays in the snippet.
    """
    me, out = aliases.issuer(ticker), {}
    for c in sorted(customers, key=lambda r: (_of_a_part(r), r.get("source") == _COMPUSTAT)):   # stable: the biggest share first
        kind = str(c.get("customer_type") or "").strip().upper()
        if kind and kind != "COMPANY":
            continue
        hit = aliases.resolve(c.get("customer") or "", names)
        pct, compustat = round(float(c["share"]) * 100, 2), c.get("source") == _COMPUSTAT
        if hit is None or pct <= 0 or aliases.issuer(hit["ticker"]) == me or hit["ticker"] in out or (
                compustat and (ticker, hit["ticker"]) in _NOT_THE_CUSTOMER):
            continue        # a share of nothing would take the place of a stated one (#2637)
        age = _age(c.get("period_end"), filed)
        out[hit["ticker"]] = {
            "dst_name": hit["name"], "dst_ticker": hit["ticker"], "relation": "customer",
            "snippet": _compustat_text(c["customer"], pct, c.get("period_end")) if compustat else (
                f"Annual report XBRL: {c['customer']} {pct:g}% of {'a part of the ' if _of_a_part(c) else ''}revenue "
                f"(period ending {c.get('period_end')}"
                + (f", {c['form']} {c['accession']})" if c.get("accession") else f", {c.get('source')})")),
            "filed": filed or str(c.get("document_date") or c.get("period_end") or ""),
            "share_pct": None if _of_a_part(c) or (age is not None and age > _COMPUSTAT_MAX_AGE) else pct,
            "source": "compustat" if compustat else "xbrl",
            "accession": c.get("accession") or None}
    return list(out.values())


#: A customer row whose year ended this many days before the filing is a prior year's share, not the current one.
_COMPUSTAT_MAX_AGE = timedelta(days=400)


def _age(period, filed) -> timedelta | None:
    """How long before the filing the row's year ended; None when either day is not known."""
    try:
        return date.fromisoformat(str(filed)[:10]) - date.fromisoformat(str(period)[:10])
    except ValueError:
        return None


def _government_edge(customers: list[dict], filed: str = "", form: str = "") -> dict | None:
    """The filer's one "US government" customer edge from its ``customer_share`` rows, or None (#1863).

    The filing's own tagged row first, the biggest share when it tags two spellings of the same total (GE). An XBRL
    label can lose the country its member keeps (``kbr:U.S.GovernmentMember`` is labelled "Government").

    Otherwise Compustat's ``GOVDOM`` rows: one label repeats per business segment, so the rows of one label are
    added; two labels can count the same sales twice and are never added, the bigger one stands. A sum over the
    whole revenue, a share of nothing and a period too old for the filing are passed over (#2637).

    A tagged share of a part of the revenue is the last choice and gives the link alone, without a share (#3086)."""
    def edge(pct: float | None, source: str, snippet: str, accession=None) -> dict:
        return {"dst_name": aliases.US_GOVERNMENT, "dst_ticker": "", "relation": "customer", "snippet": snippet,
                "filed": filed, "share_pct": pct, "source": source, "accession": accession}

    tagged = [c for c in customers if c.get("source") == "sec/filings" and round(float(c["share"]), 4) > 0
              and aliases.us_government(c.get("customer"), c.get("form") or form, c.get("member"))]
    part, tagged = [c for c in tagged if _of_a_part(c)], [c for c in tagged if not _of_a_part(c)]
    if tagged:
        c = max(tagged, key=lambda r: (float(r["share"]), str(r.get("accession") or ""), str(r["customer"])))
        pct = round(float(c["share"]) * 100, 2)
        return edge(pct, "xbrl", f"Annual report XBRL: {c['customer']} {pct:g}% of revenue (period ending "
                    f"{c.get('period_end')}, {c.get('form')} {c.get('accession')})", c.get("accession") or None)
    sums: dict[tuple[str, str], float] = {}
    for c in customers:
        if c.get("customer_type") == "GOVDOM" and aliases.us_government(c.get("customer"), form):
            k = (str(c["customer"]), str(c.get("period_end") or "")[:10])
            sums[k] = sums.get(k, 0.0) + float(c["share"])

    # An undated share cannot be called the current one.
    usable = [(share, label, period) for (label, period), share in sums.items()
              if 0 < round(share, 4) <= 1 and (age := _age(period, filed)) is not None and age <= _COMPUSTAT_MAX_AGE]
    if not usable and part:
        c = part[0]
        pct = round(float(c["share"]) * 100, 2)
        return edge(None, "xbrl", f"Annual report XBRL: {c['customer']} {pct:g}% of a part of the revenue (period ending "
                    f"{c.get('period_end')}, {c.get('form')} {c.get('accession')})", c.get("accession") or None)
    if not usable:
        return None
    share, label, period = max(usable)
    pct = round(share * 100, 2)
    return edge(pct, "compustat", _compustat_text(label, pct, period))


def _stored_customers(rows: list[dict]) -> dict[str, list[dict]]:
    """``{ticker: customer_share rows}`` of the filings' companies on the fundamentals layer; empty off it."""
    from revenuechaser.core import fundamentals_layer
    if not fundamentals_layer.reads_layer():
        return {}
    from revenuechaser.rcdata import read
    by_cik: dict[str, list[dict]] = {}
    for c in read.customer_shares({r.get("cik") for r in rows}, "revenue", read.PART_OF_REVENUE):
        by_cik.setdefault(str(c["cik"]), []).append(c)
    return {r["ticker"]: by_cik[read._cik(r.get("cik"))] for r in rows
            if r.get("cik") and read._cik(r.get("cik")) in by_cik}


def _spine_names() -> dict:
    """The spine's company names for the XBRL customers (only read when a filing has some, on the layer)."""
    from revenuechaser.rcdata import read
    return aliases.spine_names(read.identity())


def filing_edges(ticker: str, text: str, filed: str = "", customers: list[dict] | None = None,
                 names: dict | None = None, form: str = "") -> list[dict]:
    """Edges one filing states on its own, without a model: its major customers, from its XBRL or Compustat.

    ``customers`` (the filer's ``customer_share`` rows, G6) each give a ``customer`` edge with its share of
    revenue, and the US government one edge of its own (``_government_edge``, #1863). A company naming
    itself (or its other share class) is not an edge.

    The two text scans that used to feed this -- the keyword window (``mentions``) and the share sentences
    (``concentration``) -- are gone (#748): the first scored 31 of 80 on its own labelled fixture, and of the 27
    shares the second put on the board 9 were right. ``text`` is kept in the signature for the callers; nothing
    reads it here.
    """
    government = _government_edge(customers or [], filed, form)
    if government and _compustat_government(government) and (ticker, aliases.US_GOVERNMENT) in _NOT_THE_CUSTOMER:
        government = None
    return [{"src": ticker, "dst_name": c["dst_name"], "dst_ticker": c["dst_ticker"],
             "relation": c["relation"], "snippet": c["snippet"], "filed": c["filed"],
             "share_pct": c.get("share_pct"), "source": c.get("source") or "xbrl",
             "accession": c.get("accession")}
            for c in _xbrl_customer_edges(ticker, customers or [], names, filed)
            + ([government] if government else [])]


# A profile field and the relation its companies have to the filer (rcdata/sec_profile.py).
# A named competitor is no edge (#2370): the board never served one, and Relatedness reads the profiles themselves.
_PROFILE_RELATIONS = (("customers", "customer"), ("suppliers", "supplier"))


#: An answer whose filing ended its year this many days before the board's filing states an older year's shares.
_SAME_YEAR = timedelta(days=31)


def _confirmed_shares(rows: list[dict]) -> dict[str, list[dict]]:
    """``{ticker: customers with a share two sources agree on}`` (#2928, ``read.confirmed_customer_shares``) of the filings'
    companies. Shares read off an older annual report than the one on the board are left out; for a filing without a period
    end, those of any other filing."""
    from revenuechaser.rcdata import read
    by_cik = read.confirmed_customer_shares({r["cik"] for r in rows if r.get("cik")})
    out = {}
    for r in rows:
        shares = by_cik.get(read._cik(r.get("cik"))) or []
        try:
            newest = date.fromisoformat(str(r.get("period_end") or "")[:10]) - _SAME_YEAR
        except ValueError:
            current = [s for s in shares if s["accession"] and s["accession"] == r.get("accession")]
        else:
            current = [s for s in shares if s["report_date"] and s["report_date"] >= newest]
        out[str(r["ticker"]).upper()] = current
    return out


def _with_shares(profile: dict, shares: list[dict], names: dict | None = None) -> dict:
    """``profile`` with the confirmed share, and the sentence that states it, on each customer it names, and no other share:
    about a third of the shares the profile itself states were wrong (#2928). A share goes to one customer, the one of the
    same key first (``_counterparty``), then a longer or shorter form of the name, then the only one the profile gives that
    figure, when one of the two names is a label ("Customer C", "unnamed 1"). ``quote`` stays the profile's own, which
    ``edge_quotes.refuse`` was written for; the share's sentence is ``share_quote``."""
    from revenuechaser.rcdata.customer_shares import one_figure, same_name

    def key(name: str) -> str:
        hit = aliases.resolve(name, names)
        return _counterparty({"dst_name": name, "dst_ticker": hit["ticker"] if hit else ""})

    stated = [{"name": c} if isinstance(c, str) else c for c in profile.get("customers") or [] if isinstance(c, (str, dict))]
    customers = [{**c, "share": None} for c in stated]

    def give(c: dict, s: dict) -> None:
        left.remove(s)
        c.update(share=s["share"], share_quote=s["quote"], accession=s["accession"])

    left = [s for s in shares if s["name"]]
    for same in (lambda a, b: key(a) == key(b), same_name):
        for c in customers:
            name = str(c.get("name") or "").strip()
            hits = [s for s in left if same(name, s["name"])] if name and c["share"] is None else []
            hits = [s for s in hits if s["name"].lower() == name.lower()] or hits       # "Amazon" before "Amazon Web Services"
            if len(hits) == 1:              # "Acme" is neither of "Acme Europe" and "Acme Asia"
                give(c, hits[0])
    pairs = [(c, s) for c, own in zip(customers, stated) for s in left if c["share"] is None and one_figure(own, s)]
    for c, s in pairs:
        if sum(x is c for x, _s in pairs) == 1 and sum(x is s for _c, x in pairs) == 1:
            give(c, s)
    return {**profile, "customers": customers}


def profile_edges(ticker: str, profile: dict, filed: str = "", names: dict | None = None,
                  accession: str | None = None, refused: dict[str, int] | None = None) -> list[dict]:
    """``chain_mentions`` rows of one Relatedness profile (#410): each named customer and supplier, with
    its quote and its share (the board passes a profile that holds confirmed ones only, ``_with_shares``),
    resolved to a ticker through ``aliases.resolve``; a name it cannot resolve stays as text with an empty ``dst_ticker``. The filer itself is no edge. ``accession`` is the filing the profile was
    written from (plan v31 step 1(d)), carried onto every edge.

    A customer or supplier edge whose own quote states another relation is dropped (``edge_quotes.refuse``, #1142):
    the census of 20 Nov 2026 found 23 such edges in 195. ``refused`` is an optional counter the caller passes to
    collect ``{reason: n}``.

    The profile's ``named_competitors`` give no edge (#2370): they were 25,940 of 46,450 stored rows, carried no
    quote, and no board read them. The names stay in the SEC reading service's answer."""
    me, out = aliases.issuer(ticker), []
    for field, relation in _PROFILE_RELATIONS:
        for p in profile.get(field) or []:
            p = {"name": p} if isinstance(p, str) else (p if isinstance(p, dict) else {})
            name = str(p.get("name") or "").strip()
            hit = aliases.resolve(name, names) if name else None
            if hit is None and (own := _SHORT_NAME.get((ticker, aliases.strict(name)))):
                hit = {"name": name, "ticker": own}
            if hit and (ticker, hit["ticker"]) in _NOT_THE_CUSTOMER:
                hit = None
            if not name or (hit and aliases.issuer(hit["ticker"]) == me):
                continue
            # Upstream builds suppliers without a share; a supplier share can never be printed as "sales" (#2261 M3-w).
            share = p.get("share") if relation == "customer" else None
            edge = {"src": ticker, "dst_name": name, "dst_ticker": hit["ticker"] if hit else "",
                    "relation": relation, "snippet": p.get("quote") or "", "filed": filed,
                    # A 0 is a table's dash ("not above 10 %") or a customer of an earlier year: no stated share (#3078).
                    "share_pct": round(float(share) * 100, 2) or None if isinstance(share, (int, float)) else None,
                    "source": "profile", "accession": p.get("accession") or accession or None}
            reason = edge_quotes.refuse(edge)
            edge["snippet"] = p.get("share_quote") or edge["snippet"]
            if reason:
                if refused is not None:
                    refused[reason] = refused.get(reason, 0) + 1
                continue
            out.append(edge)
    return out


def _counterparty(edge: dict) -> str:
    """``aliases.counterparty``, with one key for the spellings that name the US government by themselves (#2637); a
    bare "Federal Government" needs the filer's form and is merged when the board is served. Kept here, because
    Relatedness scores on ``aliases.counterparty``."""
    if not edge.get("dst_ticker") and aliases.us_government(edge.get("dst_name")):
        edge = {"dst_name": aliases.US_GOVERNMENT}
    return aliases.counterparty(edge)


def _party_relation(edge: dict) -> tuple[str, str]:
    """The key a ``chain_mentions`` row really has: the counterparty *and* the relation (#725).

    ``(src, counterparty, relation)`` is the store's key (``core/rawstore.py``, #2371), so one company can be
    both a customer and a competitor of the same filer. Keying the merge by the company alone made the profile's first edge swallow
    every other relation of that company: an XBRL customer edge with its share of revenue vanished whenever the
    profile named the same company as a competitor (measured 12 Nov 2026: 0 of 265 ``customer_share`` rows of 121
    profiled tickers survived), and a profile edge in a second relation could never pick up a stated share.
    """
    return _counterparty(edge), edge["relation"]


def _compustat_government(edge: dict) -> bool:
    """Compustat's US-government row (``_government_edge``), the one row of its that has no ticker."""
    return edge.get("source") == "compustat" and not edge.get("dst_ticker")


def _yields(edge: dict) -> bool:
    """A Compustat row: a share the profile states wins over it. The profile holds only shares that the filing's sentence
    and a second source give alike (``_with_shares``, #2928), and Compustat often has one customer in several rows, one per
    business line (AMT to AT&T 9.92 % beside 7.08 %, 17 % in the filing; #3304). So does a customer row without a share,
    an older year's (#2995) or one of a part of the revenue (#3086)."""
    return edge.get("source") == "compustat" or (
        edge.get("source") == "xbrl" and edge.get("relation") == "customer" and edge.get("share_pct") is None)


def merge_profile(regex_edges: list[dict], prof_edges: list[dict]) -> list[dict]:
    """One filer's edges, one row per (counterparty, relation) (#725): for a pair both sources state, the filing's
    XBRL row, which the filer tagged; for any other pair, the edge of whichever source states it (plan v31 step 1(b)).
    No share is copied from one row to another: a row's share is the one its own source stated, so a served share
    always has the quote or the tagged line it came from.

    A display-only ``other`` edge (written by the keyword scan until #748; stored rows may still hold some) is the
    one exception to the per-relation key: it states no relation at all, so a profile that names that company in
    *any* relation already says more, and the ``other`` row would only double the company on the board.

    A Compustat edge (``_yields``) removes no profile edge; ``_one_per_pair`` chooses.
    """
    if not prof_edges:
        return regex_edges
    filed = {_party_relation(e) for e in regex_edges if e["relation"] != "other" and not _yields(e)}
    parties = {_counterparty(e) for e in prof_edges}
    return ([e for e in prof_edges if _party_relation(e) not in filed]
            + [e for e in regex_edges if not (e["relation"] == "other" and _counterparty(e) in parties)])


#: The SEC reading service's question this board reads (#894 step 4). Named here and not imported from
#: ``rcdata.build.sec_reads``, because that package pulls in the asker and its providers and a board import must
#: not: ``read.sec_reads`` takes the id as text. The board's test holds it to the registered question's own id.
PROFILE_QUESTION = "company.profile"


def _service_profiles(rows: list[dict]) -> tuple[dict[str, dict], dict[str, str]]:
    """``({ticker: v3 profile}, {ticker: accession})`` for ``rows``, from the SEC reading service (#894 step 4).

    The service answers by CIK and the board works in tickers, so the map is the corpus row's own ``cik`` — the
    same one the batch was read with, which is why no second ticker -> CIK source is needed and nothing here can
    fetch (the board reads the store only, ``_stored_ciks``' docstring). Both share classes of one CIK get the
    answer; ``build_edges`` then keeps one of them (#408).

    Every answer the service serves is a profile: ``read.sec_reads`` returns one row per company, an ``ok`` one before
    a newer ``partial`` one (#1555), and a ``partial`` one is a profile here because the board has always had them —
    the Relatedness table this read replaces stores a partial answer too (``module_relatedness/engine.py``), so
    dropping them would lose edges the board serves today. An answer with no accession simply carries none, as a
    stored profile without one did (plan v31 step 1(d)).

    A shell company's answer (``sec_profile.is_shell``) is a profile that names nobody: the empty map, not a missing
    one, so the links an earlier read stored for it retire (#2250 SC063-P8i-I1-p2).

    A read that fails reads as "no profiles", so the filings' own XBRL edges stand, exactly as the stored-table
    read did.
    """
    from revenuechaser.rcdata import read
    by_cik: dict[str, list[str]] = {}
    for r in rows:
        if r.get("cik"):
            by_cik.setdefault(read._cik(r["cik"]), []).append(str(r["ticker"]).upper())
    if not by_cik:
        return {}, {}
    try:
        answers = read.sec_reads(sorted(by_cik), PROFILE_QUESTION)
    except Exception:  # noqa: BLE001 - no serving file or no table yet reads as "no profiles": the XBRL edges stand
        logger.exception("value_chain: the SEC reading service could not be read; profile edges are left out")
        return {}, {}
    profiles: dict[str, dict] = {}
    accessions: dict[str, str] = {}
    for a in answers:
        v3 = a.get("answer")
        if not isinstance(v3, dict):
            continue
        for t in by_cik.get(read._cik(a["cik"]), []):
            profiles[t] = {} if sec_profile.is_shell(v3) else v3
            if a.get("accession"):
                accessions[t] = str(a["accession"])
    return profiles, accessions


#: Compustat's sum over the SEC revenue and the filing's rounded percent are one share this close, in points of a percent.
_GOVERNMENT_NEAR = 0.5


def _agreed_government(found: list[dict], named: list[dict], profile: dict, form: str = "") -> list[dict]:
    """``found`` without Compustat's US-government row when the profile names that customer with another share (#2928): the
    profile's own share is not shown any more, and Compustat's, often one agency's part of the total (HON 1.45% where the
    filing states 12.69%), does not take its place. The link stays, from the profile."""
    if not any(e["relation"] == "customer" and not e["dst_ticker"] and aliases.us_government(e["dst_name"], form) for e in named):
        return found
    stated = [c["share"] * 100 for c in profile.get("customers") or [] if isinstance(c, dict)
              and isinstance(c.get("share"), (int, float)) and aliases.us_government(str(c.get("name") or ""), form)]
    return [e for e in found if not _compustat_government(e) or not stated
            or any(abs(e["share_pct"] - x) <= _GOVERNMENT_NEAR for x in stated)]


def _pair_rank(e: dict) -> tuple:
    share = e.get("share_pct")
    # Only a customer's share is stated (#2261 M3-w); a supplier row stored before it may still carry one.
    has_share = (e.get("relation") == "customer" and isinstance(share, (int, float)) and not isinstance(share, bool)
                 and math.isfinite(share))
    return (e.get("source") == "xbrl" and not _yields(e), has_share, not _yields(e),
            share if has_share else 0.0, bool(e.get("snippet")))


def _one_share(said: dict, listed: dict) -> bool:
    """Whether a customer the profile names without a ticker is the listed one that the filing's tag or Compustat gives the
    same share (#3359): the name is its ticker, or the longer of the two names begins with the whole shorter one, blanks and
    plurals aside ("Pepsi" and Pepsico Inc, "Wal-Mart Stores" and Walmart). A shared word is no proof ("General Atomics" and
    General Dynamics), nor is one figure (UE: The TJX Companies and The Home Depot, 5.6% each)."""
    from revenuechaser.rcdata.customer_shares import NEAR
    if (said.get("source") != "profile" or listed.get("source") not in ("xbrl", "compustat") or not said.get("share_pct")
            or not listed.get("share_pct") or abs(said["share_pct"] - listed["share_pct"]) > NEAR * 100):
        return False
    name = said.get("dst_name") or ""
    words = [[w.removesuffix("S") for w in aliases.strict(n).split()] for n in (name, listed.get("dst_name") or "")]
    short, full = sorted(words, key=lambda w: len("".join(w)))
    one = "".join(short)
    return name == listed.get("dst_ticker") or (
        len(one) >= 3 and "KGAA" not in full        # Merck KGaA is not Merck, and Intelsat not Intel
        and one in {x for i in range(len(full)) for x in ("".join(full[:i + 1]), "".join(full[:i + 1]).removesuffix("CO"))})


def _one_per_pair(edges: list[dict]) -> list[dict]:
    """One edge per ``(src, counterparty, relation)`` (#2371): two spellings of one company ("Apple", "Apple Inc.")
    in one relation are one row. The winner is kept whole, never pieced from two rows: the filer's tagged XBRL line
    first (``merge_profile``'s rule, #725), then a stated customer share, the filing's own before Compustat's (#1863,
    #3304) and the bigger first (what the board ranks by), then a quote (the evidence), then the first one seen.

    A resolved and an unresolved name share a pair in two cases only: the unresolved one is the short form of exactly one
    resolved party of the same filer and relation, word for word ("Takeda" beside Takeda Pharmaceutical, "Lilly" beside
    Eli Lilly; #2999), or a customer of the same share in another spelling (``_one_share``). "Merck KGaA" beside Merck
    (MRK) is longer, so it stays a company of its own.

    Two unresolved names are one row when the longer one, and only one such, adds nothing but generic name words at its
    end ("STEMCELL" beside "STEMCELL Technologies", #3198). A word in front makes another party ("International managed
    care" beside "Managed care"), and a label ("Customer A") says nothing about who it is."""
    best: dict[tuple, dict] = {}
    for e in edges:
        k = (e.get("src"), _counterparty(e), e.get("relation"))
        if k not in best or _pair_rank(e) > _pair_rank(best[k]):
            best[k] = e
    named: dict[tuple, list[tuple]] = {}
    for k, e in best.items():
        if e.get("dst_ticker"):
            named.setdefault((k[0], k[2]), []).append(k)
    alike = [(k, n) for k, e in best.items() if not e.get("dst_ticker") for n in named.get((k[0], k[2]), ())
             if _one_share(e, best[n])]
    alike = {(k, n) for k, n in alike if sum(k == j or n == m for j, m in alike) == 1}      # two that could be it decide nothing
    listed = {n: aliases.strict(best[n].get("dst_name") or "") for rows in named.values() for n in rows}    # before any row moves
    for k, e in list(best.items()):
        short = "" if e.get("dst_ticker") else aliases.strict(e.get("dst_name") or "")
        full = [n for n in named.get((k[0], k[2]), ()) if short and
                (f" {short} " in f" {listed[n]} " or (k, n) in alike)]
        if len(full) == 1:
            if _pair_rank(e) > _pair_rank(best[full[0]]):
                best[full[0]] = {**e, "dst_ticker": best[full[0]]["dst_ticker"]}
            del best[k]
    longer: dict[tuple, list[tuple]] = {}
    for k, e in best.items():
        name = e.get("dst_name") or ""
        if not e.get("dst_ticker") and aliases.strict(name).startswith(aliases.normalize(name) + " "):
            longer.setdefault((k[0], k[2], aliases.normalize(name)), []).append(k)
    for k, e in list(best.items()):
        name = e.get("dst_name") or ""
        short = "" if e.get("dst_ticker") or aliases.unnamed(name) else aliases.strict(name)
        full = longer.get((k[0], k[2], short), []) if short else []
        if len(full) == 1:
            del best[full[0] if _pair_rank(e) > _pair_rank(best[full[0]]) else k]
    return list(best.values())


def build_edges(info: dict | None = None) -> list[dict]:
    """Recompute mentions from the cached corpus and persist them.

    A caller that passes ``info`` (the result history, #387) learns how many filings were read (``filings``) and
    whether the stored edges were kept because none came out (``kept``)."""
    edges: list[dict] = []
    covered: set[str] = set()   # the tickers this run scanned: only their stored keys can be retired
    n_filings, names = 0, None
    # #2273 item 5: a scanned filer this run read no profile for (the read failed, or the service holds no answer
    # for its CIK) keeps its stored profile edges: "no answer" is not "the profile names nobody".
    no_profile: set[str] = set()
    # Of these, the ones whose batch was read: they have no profile, so nothing confirms its stored shares (#2928). A
    # batch without any profile is a failed read, whose stored shares stay.
    unconfirmed: set[str] = set()
    forms: dict[str, str] = {}
    refused: dict[str, int] = {}          # #1142: quotes that state another relation, by reason
    unnamed: dict[str, list[str]] = {}   # D: the customers each filing tags without a name ("Customer A")
    for rows in _corpus_batches():
        n_filings += len(rows)
        # Per batch, not once for the whole board: the batch is what holds the CIKs the service is asked for, and
        # one batch's answers are all that is held at a time (``_LAYER_BATCH``'s memory guard, #841).
        profiles, accessions = _service_profiles(rows)
        try:
            shares = _confirmed_shares(rows) if profiles else {}
        except Exception:  # noqa: BLE001 - as a failed profile read: the stored profile edges stay with their shares
            logger.exception("value_chain: the confirmed customer shares could not be read; profile edges are left out")
            profiles, accessions, shares = {}, {}, {}
        customers = _stored_customers(rows)
        if (customers or profiles) and names is None:
            names = _spine_names()
        twins = {t for others in aliases.share_class_groups(rows).values() for t in others}
        for f in rows:
            t, filed = f["ticker"], f.get("filed") or ""
            if t in twins:
                covered.add(t)      # its edges come from the issuer's kept ticker; a stored row of its own retires
                continue
            # ``splitter.base``: a label can carry suspect flags (``missing;suspect:S1``), and a bare ``==`` would
            # read such a row as having text.
            text = "" if splitter.base(f.get("quality")) == "missing" else (f.get("item_text") or "")
            if not text and t not in customers and t not in profiles:
                continue
            covered.add(t)
            if t not in profiles:
                no_profile.add(t)
                forms[t] = f.get("form") or ""
                if profiles:
                    unconfirmed.add(t)
            # The filing and Compustat word the same customer their own way ("Customer A", "One customer"): the source
            # that names the most is the count, the filing on a tie; the two are never added up (#2637).
            anon: dict[bool, dict[str, str]] = {}
            for c in customers.get(t) or []:
                if aliases.unnamed(c.get("customer")):
                    anon.setdefault(c.get("source") == _COMPUSTAT, {})[aliases._key(c["customer"])] = str(c["customer"])
            if anon:
                unnamed[t] = list(max(anon.items(), key=lambda a: (len(a[1]), not a[0]))[1].values())
            found = filing_edges(t, text, filed, customers.get(t), names, f.get("form") or "")
            if t in profiles:
                profile = _with_shares(profiles[t], shares.get(t) or [], names)
                named = profile_edges(t, profile, filed, names, accessions.get(t), refused)
                found = merge_profile(_agreed_government(found, named, profiles[t], f.get("form") or ""), named)
            edges.extend(_one_per_pair(found))
    rawstore.ensure_table("chain_mentions")
    if no_profile:
        # A stored profile row of the US government stays when its filer has no profile in this run, so Compustat's row is left
        # out beside it (#1863), also beside one an earlier run emptied (#2928). It takes the row's place only where the
        # share goes anyway (``unconfirmed``) and the two agree (``_agreed_government``). A company row that lost its share
        # to its age (#2995) takes no stored profile row's place at all, and Compustat's not that of one that keeps its share.
        stored: dict[str, list[dict]] = {}
        linked: dict[tuple, float | None] = {}      # the share each of these links keeps
        for r in rawstore.get_all("chain_mentions"):
            if r["src"] in no_profile and r.get("source") == "profile":
                linked[r["src"], _counterparty(r), r["relation"]] = None if r["src"] in unconfirmed else r.get("share_pct")
            if (r["src"] in no_profile and r.get("source") == "profile" and r["relation"] == "customer"
                    and not r.get("dst_ticker") and aliases.us_government(r.get("dst_name"), forms[r["src"]])):
                stored.setdefault(r["src"], []).append(r)
        edges = [e for e in edges if not _compustat_government(e) or all(
            e["src"] in unconfirmed and r.get("share_pct") is not None and _counterparty(r) == _counterparty(e)
            and abs(e["share_pct"] - r["share_pct"]) <= _GOVERNMENT_NEAR for r in stored.get(e["src"], []))]
        edges = [e for e in edges if _compustat_government(e) or not _yields(e)
                 or (k := (e["src"], _counterparty(e), e["relation"])) not in linked
                 or (e.get("share_pct") is not None and linked[k] is None)]
    if info is not None:
        info.update(filings=n_filings, kept=not edges, retired=0, unnamed=unnamed, no_profile=0)
    if not edges:
        # No filing yielded an edge (every row missing or text-less, an empty corpus): a degraded run retires
        # nothing. Keep the stored edges and return what the store holds, so the board, ``n_mentions`` and a
        # later Refresh agree (#284).
        kept = rawstore.get_all("chain_mentions")
        logger.warning("value_chain: no edges came out of %d filings; kept the %d stored chain_mentions",
                       n_filings, len(kept))
        return kept
    retired = _sync_mentions(edges, covered, no_profile, unconfirmed)
    if info is not None:
        info["retired"] = retired
        info["quote_refused"] = dict(sorted(refused.items()))
    logger.info("value_chain: %d chain_mentions written, %d retired, %d profile edges refused by their quote (%s)",
                len(edges), retired, sum(refused.values()), dict(sorted(refused.items())) or "-")
    # A ticker this run did not scan keeps its stored edges, and they stay on the board; so do the stored profile
    # edges of a scanned filer this run read no profile for (#2273 item 5).
    kept = [r for r in rawstore.get_all("chain_mentions")
            if r["src"] in no_profile and r.get("source") == "profile"]
    if info is not None:
        info["no_profile"] = len({r["src"] for r in kept})      # filers whose earlier profile links stay
    return edges + [r for r in rawstore.get_all("chain_mentions") if r["src"] not in covered] + kept


_MENTION_KEY = ("src", "counterparty", "relation")   # the MANIFEST key of chain_mentions (#2371)


def _sync_mentions(edges: list[dict], covered: set[str], no_profile: set[str] = frozenset(),
                   unconfirmed: set[str] = frozenset()) -> int:
    """Upsert ``edges`` by key and delete, in the same transaction, only the stored keys of the ``covered`` tickers
    this run no longer produces (plan 2026-11-08 §10: a board table is never written from scratch, #863). Returns
    the number of rows retired.

    A ``no_profile`` filer (scanned, but this run read no profile for it) keeps its stored ``source = 'profile'``
    rows: a failed or missing SEC read must not retire what the last good read stated (#2273 item 5). Its other
    rows sync as usual, and a new edge on the same key replaces the stored profile row. The rows an ``unconfirmed`` filer
    keeps lose their share: no answer states it any more (#2928).

    The ``competitor`` rows stored before #2370 stay: no run writes one any more, and removing them is avo's word
    ("sil"), not a side effect of a sync.

    A row stored before #2371 has no ``counterparty`` yet. A covered filer's such rows are replaced in the same
    transaction, so the move to the new key is the normal sync, never a whole-table rewrite; a filer the run did not
    cover keeps them (the board dedupes them when it serves, ``_one_per_pair``)."""
    # One row per key: the "replace" write does not dedupe a batch and the table has no PRIMARY KEY.
    edges = [{**e, "counterparty": _counterparty(e)} for e in _one_per_pair(edges)]
    new = {tuple(e.get(k) for k in _MENTION_KEY) for e in edges}

    def _write(tx):
        tx.ensure_table("chain_mentions")      # adds the counterparty column to an old file (ALTER)
        gone = [(src, cp, rel) for src, cp, rel, source in tx.execute(
                    "SELECT src, counterparty, relation, source FROM chain_mentions "
                    "WHERE counterparty IS NOT NULL").fetchall()
                if src in covered and (src, cp, rel) not in new and rel != "competitor"
                and not (src in no_profile and source == "profile")]
        srcs, unkeyed = sorted(covered), 0
        for i in range(0, len(srcs), 500):
            chunk = srcs[i:i + 500]
            keep = [t for t in chunk if t in no_profile]
            where = ("counterparty IS NULL AND relation IS DISTINCT FROM 'competitor' AND src IN ("
                     + ", ".join("?" * len(chunk)) + ")")
            if keep:
                where += (" AND NOT (source IS NOT DISTINCT FROM 'profile' AND src IN ("
                          + ", ".join("?" * len(keep)) + "))")
            unkeyed += tx.execute(f"SELECT count(*) FROM chain_mentions WHERE {where}", chunk + keep).fetchone()[0]
            tx.execute(f"DELETE FROM chain_mentions WHERE {where}", chunk + keep)
        for i in range(0, len(gone), 500):
            chunk = gone[i:i + 500]
            tx.execute("DELETE FROM chain_mentions WHERE (src, counterparty, relation) IN ("
                       + ", ".join(["(?, ?, ?)"] * len(chunk)) + ")", [v for k in chunk for v in k])
        bare = sorted(unconfirmed)
        for i in range(0, len(bare), 500):
            chunk = bare[i:i + 500]
            tx.execute("UPDATE chain_mentions SET share_pct = NULL WHERE source = 'profile' AND share_pct IS NOT NULL "
                       f"AND src IN ({', '.join('?' * len(chunk))})", chunk)
        tx.write_rows("chain_mentions", edges)
        return len(gone) + unkeyed

    return rawstore.atomic(_write, db=_DB)


def _board_filings(filings: list[dict], ciks: dict[str, str] | None = None) -> list[dict]:
    """Filing rows plus the fields the universal dashboard filters need. The class of a company that carries its links
    (``aliases.share_class_groups``) has the indexes of every class and lists the others in ``also`` (#3053)."""
    from revenuechaser.core.index_registry import of_all_classes
    from revenuechaser.core.gics_map import sector_or_unclassified, sector_path
    from revenuechaser.core.universe import filter_fields
    meta = filter_fields([f["ticker"] for f in filings])
    classes = aliases.share_class_groups([{"ticker": f["ticker"], "cik": (ciks or {}).get(f["ticker"]) or f.get("cik")}
                                          for f in filings])
    out = []
    for f in sorted(filings, key=lambda r: r["ticker"]):
        m = meta.get(f["ticker"]) or {}
        out.append({
            "ticker": f["ticker"], "form": f.get("form"), "filed": f.get("filed"),
            "quality": f.get("quality"), "primary_doc": f.get("primary_doc"),
            "name": m.get("name") or f["ticker"],
            "sector": sector_or_unclassified(m.get("sector")),
            "industry": m.get("industry") or "",
            "market_cap": m.get("market_cap"),
            "earnings_date": m.get("earnings_date"),
            "index": of_all_classes(f["ticker"], classes.get(f["ticker"], []), meta),
            "also": classes.get(f["ticker"], []),
            # The shared filter row (core.universe.filter_fields, #383 C1b).
            "gics": m.get("gics") or sector_path(sector_or_unclassified(m.get("sector")), m.get("industry") or ""),
            "theme_ids": m.get("theme_ids") or [],
        })
    return out


#: "Customer A", "Distributor 2": one label of a list the filing itself numbers.
_LISTED = re.compile(r"\s*(\w+) ([A-Z]|[0-9]{1,2})\s*", re.I)


def _unnamed_count(stated: list[str], profile: list[str]) -> int:
    """How many unnamed customers a row speaks of: the most that one source names, never the two added up, because the
    profile words the filing's customers its own way ("Major Customer A" is its "Customer A", #2637). Labels of one list
    are joined: a filing's "Distributor 1" and "Distributor 2" and the profile's "Distributor 1" and "Distributor 3" are
    three parties (ADI)."""
    lists: dict = {i: {aliases._key(n) for n in names} for i, names in enumerate((stated, profile))}
    for m in filter(None, map(_LISTED.fullmatch, [*stated, *profile])):
        lists.setdefault((m[1].lower(), m[2].isdigit()), set()).add(m[2].upper())
    return max(map(len, lists.values()))


def _board_payload(filings: list[dict], edges: list[dict], as_of: str,
                   fetch: dict | None) -> dict:
    """The board's payload. Filings and edges of an excluded security type (Identity
    R4, #87: funds, SPACs, preferreds, ...) are left out of it; the stored rows stay. So are the edges of a filer
    outside the board's universe (#2431 BD-P9-D10).

    Only the filing's own ticker and an edge's ``src`` are filtered — a counterparty
    (``dst``) is a name in a filing's text, whatever type it is. A filer synced earlier that has left the
    universe since is not served (#2431).
    """
    from revenuechaser.core.universe import (BOARD_OPERATING_ONLY, classification_universe, excluded_tickers,
                                             theme_catalog)
    excluded = excluded_tickers()
    filings = [f for f in filings if f["ticker"] not in excluded]
    edges = [e for e in edges if e.get("src") not in excluded and e.get("relation") in config.SERVED_RELATIONS]
    universe = classification_universe(operating_only=BOARD_OPERATING_ONLY["module_value_chain"],
                                       board="value_chain")
    # #2431 BD-P9-D10: a filer that left the board's universe keeps its stored rows (the store may hold wider than
    # the universe, rules.md section 4), but the board serves the universe's filers only: 338 edges of 39 such
    # sources were served (Muse, 13 Dec 2026 copy). An empty universe (no spine yet) filters nothing.
    members = set(universe)
    outside = sum(1 for e in edges if e.get("src") not in members) if members else 0
    if outside:
        edges = [e for e in edges if e.get("src") in members]
    # Plan v31 step 1(f): a profile edge waits for the census; the count says what the switch holds back.
    profile_hidden = 0 if config.SERVE_PROFILE_EDGES else sum(1 for e in edges if e.get("source") == "profile")
    if profile_hidden:
        edges = [e for e in edges if e.get("source") != "profile"]
    # Rows stored before #2371 can hold two spellings of one counterparty until a sync covers their filer; the board
    # serves one. The US government is one party under one name, however a filer spells it (#1863); the store keeps
    # the filer's own words.
    forms = {f["ticker"]: f.get("form") for f in filings}
    edges = _one_per_pair([{**e, "dst_name": aliases.US_GOVERNMENT}
                           if not e.get("dst_ticker")
                           and aliases.us_government(e.get("dst_name"), forms.get(e.get("src"))) else e
                           for e in edges])
    # D (owner, 17 Nov 2026): a customer the filing does not name is no node on the graph; its company's row says
    # "also N unnamed customers". An unresolved supplier is hidden too, but only a customer is counted there
    # (#2261 F3). Only served, the stored rows stay.
    meta = _stored_meta()
    unnamed, profile_unnamed = _json_dict(meta.get("unnamed_customers")), {}
    served = []
    for e in edges:
        if not e.get("dst_ticker") and aliases.unnamed(e.get("dst_name")):
            if e.get("relation") == "customer":
                profile_unnamed.setdefault(e.get("src"), []).append(e["dst_name"])
        else:
            served.append(e)
    edges, private_review = private_marks(served)
    universe_total = len(universe)
    # Universe tickers with no filing row that are known not to be fetchable:
    # a recorded miss, or no CIK in the stored map (reads only).
    have = {f["ticker"] for f in filings}
    layer = _reads_layer()
    # On the layer nothing is downloaded, so a ``miss:`` key (the old download path's record) says nothing about
    # what the SEC layer holds: a name with no layer filing is pending until the SEC service stores one.
    misses, ciks = ({} if layer else stored_misses()), _stored_ciks()
    unfiled = [t for t in universe if t not in have and t not in excluded]
    no_cik = {t for t in unfiled if ciks and not ciks.get(t)}
    missed = {t for t in unfiled if t in misses} - no_cik
    # Pending is always read from the store (D4, DF58): a Fetch's own ``pending`` is its to-do list before it
    # ran, so it still holds the names it just wrote; it stays in ``fetch`` for the job message. Counting the
    # unfiled universe names, not ``universe_total - len(filings)``, keeps a stored filing of a name now
    # below the floor from hiding a pending one; it is the count a Refresh's ``fetch_corpus`` gives.
    pending = len(unfiled) - len(no_cik) - len(missed)
    board_filings = _board_filings(filings, ciks)
    for f in board_filings:
        f["unnamed_customers"] = _unnamed_count(unnamed.get(f["ticker"]) or [], profile_unnamed.get(f["ticker"]) or [])
    return {
        "as_of": as_of,
        # The day the data is of; ``as_of`` is the clock time of the sync (#3033).
        "data_as_of": max((str(f["filed"]) for f in board_filings if f["filed"]), default=None),
        "filings": board_filings,
        "edges": edges,
        "fetch": fetch,
        "universe_total": universe_total,
        "pending": pending,
        "misses": len(missed),
        "no_cik": len(no_cik),
        "corpus": "layer" if layer else _TABLE,
        "profile_hidden": profile_hidden,
        # #2431 BD-P9-D10: stored links of filers outside the universe, not served.
        "outside_universe": outside,
        # G-F (#284): the last sync found no edge and kept the stored ones; the board says so.
        "kept": meta.get("edges_kept") == "1",
        # Hand-labelled fixture precision (file read only: no store, no network).
        "precision": precision_mod.gate(served=edges),
        # The Theme facet's vocabulary: the pinned theme run (#383 C1b), a store read.
        "theme_catalog": theme_catalog(),
        # #1674: private names the funds hold that wait for avo's mark before they get a chip (round 4 P1).
        "private_review": private_review,
        # #3023: held keys that may be a chip company under a second spelling, for a person to judge.
        "private_spellings": private_spellings(),
    }


def _first_word(name: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).split()
    return words[0] if words else ""


def private_marks(edges: list[dict]) -> tuple[list[dict], list[dict]]:
    """``edges`` with the private-company chip (#1674) on each unresolved counterparty that earns one, and the
    names the funds hold that still wait for avo's mark.

    Read when the board is served, from ``rcdata.read.fund_private_marks`` (the need ``ownership.fund_private_marks``,
    in this board's planned reads until it migrates to the needs API): ``chain_mentions`` does not
    change, so no Value Chain sync. An edge gets ``private_mark`` when its ``dst_name``'s company key is one the funds
    hold, is on ``config.PRIVATE_ALLOWED`` and not on ``config.PRIVATE_DENIED``, the mark is at least
    ``config.PRIVATE_MIN_USD``, and the quote names the counterparty: the first word of ``dst_name`` is in the
    snippet (Grok xReview round 3 C1; row 5, CRGO's "Anthropic" whose quote never names it). A held key off the allow
    list is returned in the second list with its pairs, never chipped.
    """
    from revenuechaser.rcdata import private_names, read

    keys = {e.get("dst_name"): private_names.company_key(e.get("dst_name")) for e in edges if not e.get("dst_ticker")}
    wanted = sorted({k for k in keys.values() if k and k not in config.PRIVATE_DENIED})
    if not wanted:
        return edges, []
    # A company that has since listed (Anthropic, avo 6 Dec 2026 23:03: "antropic borsaya girdi yeni") is no private
    # company any more, whatever the funds' last quarter says: a key the spine's own names reach gets no chip.
    listed = {private_names.company_key(r.get("name")) for r in read.identity()}
    marks = {r["company_key"]: r for r in read.fund_private_marks(wanted)
             if (r.get("value_usd") or 0) >= config.PRIVATE_MIN_USD and r["company_key"] not in listed}
    out, review = [], {}
    for e in edges:
        mark = None if e.get("dst_ticker") else marks.get(keys.get(e.get("dst_name")))
        word = _first_word(e.get("dst_name"))
        if mark and word and re.search(rf"\b{re.escape(word)}\b", e.get("snippet") or "", re.I):
            if mark["company_key"] in config.PRIVATE_ALLOWED:
                e = {**e, "private_mark": {c: mark.get(c) for c in _MARK_COLUMNS}}
            else:
                item = review.setdefault(mark["company_key"], {**{c: mark.get(c) for c in _MARK_COLUMNS},
                                                               "pairs": []})
                item["pairs"].append({c: e.get(c) for c in ("src", "dst_name", "relation", "snippet")})
        out.append(e)
    return out, sorted(review.values(), key=lambda r: -(r.get("value_usd") or 0))


def private_spellings() -> list[dict]:
    """The held company keys that start with a chip company's key and are not judged yet (#3023: Crusoe's chip showed
    192M while 211M more stood under "crusoe energy systems"), biggest value first. A shared start is no proof, so
    nothing is joined here: a key proven to be the same company goes into ``rcdata.private_names.ALIASES``, another
    company's into ``config.PRIVATE_DENIED``.

    shortcut: the table holds keys of two or more funds, and only a shared start is looked at, so a spelling one fund
    writes or one that starts otherwise ("open ai") is not seen; widen it when a chip is found short again."""
    from revenuechaser.rcdata import read

    return [{"chip": chip, **{c: r.get(c) for c in _MARK_COLUMNS}}
            for r in read.fund_private_marks() if r["company_key"] not in config.PRIVATE_DENIED
            for chip in sorted(config.PRIVATE_ALLOWED) if r["company_key"].startswith(chip + " ")]


#: What a chip shows of a ``fund_private_holding`` row.
_MARK_COLUMNS = ("company_key", "company_name", "funds", "value_usd", "period_from", "period_to", "filed_last",
                 "issuer_names")


def run(no_fetch: bool = False, tickers: list[str] | None = None,
        limit: int | None = None, force: bool = False, run_id: str | None = None) -> dict:
    """The board's payload. ``run_id`` is kept for the callers; the result history it keyed went with history.duckdb
    (#860). A Refresh writes nothing."""
    if not no_fetch:
        health_mod.EDGAR.reset()      # this run's SEC calls only (#299); a Refresh makes none
    fetch = fetch_corpus(tickers=tickers, no_fetch=no_fetch, limit=limit, force=force)
    if no_fetch:
        # Refresh is pure: it re-renders what the store holds and writes nothing,
        # so ``chain_meta.last_sync`` never claims a sync that did not happen.
        # Rescanning Item 1/4 for the live universe would hang the request thread.
        rawstore.ensure_table("chain_mentions")
        edges = rawstore.get_all("chain_mentions")
        filings = _board_filings_rows()
        # No stored sync means nothing was ever synced: the header says so, rather than printing today (#392).
        return _board_payload(filings, edges, _stored_sync() or "", fetch)
    info: dict = {}
    edges = build_edges(info)
    filings = _board_filings_rows()
    as_of = _now()
    inp = _input_state() if _reads_layer() else None
    rawstore.ensure_table("chain_meta")
    # write_rows, not replace_all: chain_meta is a "replace" table keyed by
    # ``key``, so only these keys are rewritten and the ``miss:`` keys survive.
    fetched_at = time.time()
    rawstore.write_rows("chain_meta", [
        {"key": "last_sync", "value": as_of, "fetched_at": fetched_at},
        {"key": "n_filings", "value": str(len(filings)), "fetched_at": fetched_at},
        {"key": "n_mentions", "value": str(len(edges)), "fetched_at": fetched_at},
        {"key": "edges_kept", "value": "1" if info.get("kept") else "0", "fetched_at": fetched_at},
        {"key": "unnamed_customers", "value": json.dumps(info.get("unnamed") or {}), "fetched_at": fetched_at},
    ])
    if inp is not None:
        # #2334 NC2-D8: what the sync read, beside ``last_sync``, so a fresh sync of old filings is on record.
        rawstore.write_rows("chain_meta", [{"key": "input_state", "value": json.dumps(inp), "fetched_at": fetched_at}])
    payload = _board_payload(filings, edges, as_of, fetch)
    if _reads_layer():
        payload["input"] = inp          # None: the input's age could not be read
    payload["no_profile"] = info.get("no_profile", 0)
    # The banner the board already renders, and the run's recorded health (#299). A Refresh leaves the field
    # out, so re-rendering never replaces a Fetch's banner with zeros.
    payload["provider_health"] = health_mod.EDGAR.health()
    return payload


#: The reader the sync's corpus comes from (``_layer_filings``). Its need is looked up by this reader rather than
#: named here: this board has not declared its needs yet (``rcdata/needs/boards.py`` UNDECLARED), and a quoted need
#: name in an undeclared board fails ``test_no_board_names_a_need_it_has_not_declared``.
_INPUT_READER = "form_business"


def _input_state() -> dict | None:
    """How new the business sections this sync read are, as the needs API judges the whole table (#2334 NC2-D8).

    A sync on its nightly cadence rebuilt the links from a ``sec/forms`` input that had stopped at 4 Dec 2026, and
    nothing said so: ``last_sync`` read fresh. ``sec.business`` is judged by its newest filing day against
    ``catalog.TABLE_MAX_LAG_DAYS`` (#2377), so a stopped fetch reads ``stale`` here and the job message says it.
    ``None`` when the summary cannot be read; the sync itself never fails on it."""
    need = _INPUT_READER
    try:
        from revenuechaser.rcdata.needs import catalog, serve
        need = next(n for n, spec in catalog.NEEDS.items() if spec.reader_name == _INPUT_READER)
        s = serve.summary(need, count=False)
    except Exception:  # noqa: BLE001 - a health note, never a reason to fail the sync
        logger.exception("value_chain: could not judge how new the %s input is", need)
        return None
    f = s.get("freshness") or {}
    state = {"need": need, "state": s.get("state"),
             "newest": str(f["as_of_session"]) if f.get("as_of_session") is not None else None,
             "lag_days": f.get("lag_sessions"), "max_lag_days": f.get("max_lag")}
    if state["state"] != "fresh":
        logger.warning("value_chain: the %s input is %s (newest filing %s, %s days, bound %s); the links are rebuilt "
                       "from it as it is", need, state["state"], state["newest"], state["lag_days"],
                       state["max_lag_days"])
    return state


def _stored_meta() -> dict[str, str]:
    return {r["key"]: r["value"] for r in rawstore.get_all("chain_meta")}


def _json_dict(value) -> dict:
    try:
        out = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return {}
    return out if isinstance(out, dict) else {}


def _stored_sync() -> str | None:
    return _stored_meta().get("last_sync")


def load_payload() -> dict:
    """Board payload from the store (zero network)."""
    filings = _board_filings_rows()
    edges = rawstore.get_all("chain_mentions")
    return _board_payload(filings, edges, _stored_sync() or "", None)      # never today when nothing synced (#392)


def _norm(edges: list[dict]) -> dict[str, list[dict]]:
    """Index edges by source ticker."""
    out: dict[str, list[dict]] = {}
    for e in edges:
        out.setdefault(e["src"], []).append(e)
    return out


def edge_index(edges: list[dict]) -> dict[str, dict]:
    """Edges by source and by resolved target, built once for many ``focal_graph``
    calls (#118 C19: a per-ticker rebuild made the board O(tickers x edges))."""
    by_dst: dict = {}
    for e in edges:
        by_dst.setdefault(e.get("dst_ticker"), []).append(e)
    return {"by_src": _norm(edges), "by_dst": by_dst}


# Seen from the focal company, an incoming edge's relation is the other way round (#405).
_GRAPH_CACHE: dict = {}
_GRAPH_LOCK = threading.Lock()


def focal_from_payload_file(path: Path, ticker: str, depth: int = 2) -> dict | None:
    """One company's graph from the board's last payload file (``runners.VALUE_CHAIN_JSON``), for the per-ticker
    endpoint the page fetches when a company is picked. ``None`` when no run has written the file yet.

    The file holds the edges the board serves, so the graph is the one the page used to embed for every ticker
    (14.6 MB on homesrv, claude-coordinator PR #919 section 8). The edges and their index are read once per file
    version (path, mtime, size), so a request reads no store and waits on no job's writer lock."""
    try:
        st = Path(path).stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    with _GRAPH_LOCK:
        if _GRAPH_CACHE.get("key") != key:
            edges = json.loads(Path(path).read_text(encoding="utf-8")).get("edges") or []
            _GRAPH_CACHE.clear()
            _GRAPH_CACHE.update(key=key, edges=edges, index=edge_index(edges))
        edges, index = _GRAPH_CACHE["edges"], _GRAPH_CACHE["index"]
    return focal_graph(edges, ticker, depth=depth, index=index)


_INVERSE = {"supplier": "customer", "customer": "supplier"}


def focal_graph(edges: list[dict], ticker: str, depth: int = 2,
                max_hop2: int = config.MAX_HOP2, index: dict | None = None) -> dict:
    """Upstream/downstream edges for ``ticker`` plus one more hop on resolved names.

    Hop 2 only follows resolved supplier/customer edges (never ``other``, never a
    private name), and is capped so the sankey stays readable. A link is listed once, however many ways lead to it: a
    middle company that is both supplier and customer, or a link back to ``ticker`` (#3078). ``index`` is an
    optional prebuilt ``edge_index(edges)``; without it one is built per call.
    """
    ticker = (ticker or "").upper()
    index = index or edge_index(edges)
    by_src = index["by_src"]
    links: list[dict] = []
    listed: set[tuple] = set()

    def _add(e, hop, incoming=False) -> bool:
        """Add the link unless it is listed already; True when it was added."""
        key = (e["src"], e.get("dst_ticker") or e["dst_name"], e["relation"])
        if key in listed:
            return False
        listed.add(key)
        # ``share_pct``: the share of the filer's (``src``'s) sales the edge states (#387 D7); None when it states
        # none and on an edge stored before the column.
        # ``relation`` stays the filing's own statement, which the page's sentence quotes ("NXPI's filing names
        # AAPL as a possible customer"). ``focal_relation`` is the same relationship seen from the focal company,
        # which is what the legend defines and the chip and colour must read (#405): on an incoming edge the
        # filer's customer is the focal company's supplier.
        links.append({"src": e["src"], "dst": e.get("dst_ticker") or e["dst_name"],
                      "dst_ticker": e.get("dst_ticker") or "",
                      "relation": e["relation"],
                      "focal_relation": _INVERSE.get(e["relation"], e["relation"]) if incoming else e["relation"],
                      "snippet": e.get("snippet") or "",
                      "share_pct": e.get("share_pct"), "hop": hop, "incoming": incoming,
                      # #1674: the registered funds' mark of a private counterparty, when it earned a chip.
                      **({"private_mark": e["private_mark"]} if e.get("private_mark") else {}),
                      # #410: the edge's source; absent on an edge stored before the column.
                      **({"source": e["source"]} if e.get("source") else {})})
        return True

    first = [e for e in by_src.get(ticker, []) if e["relation"] in ("supplier", "customer")]
    for e in first:
        _add(e, 1)
    # Incoming: other issuers' filings that name this company. The link keeps the
    # filing's direction (src names dst); it never seeds a second hop.
    for e in index["by_dst"].get(ticker, []):
        if e["src"] != ticker and e["relation"] in ("supplier", "customer"):
            _add(e, 1, incoming=True)
    if depth >= 2:
        hop2 = 0
        for e in first:
            dst = e.get("dst_ticker")
            if not dst or hop2 >= max_hop2:
                continue
            for e2 in by_src.get(dst, []):
                if e2["relation"] not in ("supplier", "customer"):
                    continue
                hop2 += _add(e2, 2)
                if hop2 >= max_hop2:
                    break
    return {"ticker": ticker, "links": links}
