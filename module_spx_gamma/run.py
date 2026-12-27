"""End-to-end pipeline: fetch -> normalize -> chart -> render (SHA-256 audit)."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
from datetime import date
from functools import partial
from pathlib import Path

from revenuechaser.core.calendar import is_trading_day, today_ny
from revenuechaser.core.providers.unusual_whales import UWClient

from .charts import position_map
from .charts.tornado import build_tornado_fig
from .config import DATA_ROOT, TICKER, UW_API_TOKEN
from . import store
from .brier import record_probs, score_pending, week_close
from .normalize import day_source, normalize_snapshot
from .render import render_html, render_markdown
from .scenarios import build_scenarios, scenario_bands
from .raw_day import load_raw_day
from .snapshot import SnapshotError, fetch_snapshot
from . import chain_day, store_reads

logger = logging.getLogger(__name__)

#: Where a Fetch takes a new day from: the stored ThetaData chain since Unusual Whales ended (#2014 step 1.9).
#: Only "chain" and "uw" are accepted; ``run`` refuses any other value (#2168).
#: shortcut: "uw" keeps the old UW fetch path alive for the tests that drive the build through it; it goes with the
#: PR that deletes the UW fetch code.
FETCH_SOURCE = os.environ.get("RC_SPX_FETCH_SOURCE", "chain")

HISTORY_LOOKBACK_DAYS = 10  # how far back a Fetch's backfill looks for a missing session (every day is kept, D2)


def _load_history() -> dict:
    """The daily GEX record, every stored day (``spx_gex_daily``), as ``{date: record}``.

    The week's close mark comes from the date: a row stored before #3046 has it off on the eve of a Friday holiday."""
    return {day: {**record, "is_friday_close": _closes_its_week(day)} for day, record in store.gex_days().items()}


def _closes_its_week(day: str) -> bool:
    try:
        return week_close(date.fromisoformat(day)) == date.fromisoformat(day)
    except ValueError:
        return False


def gex_record(snapshot: dict, asof_date: str) -> dict:
    """The day's EOD GEX record from a normalized snapshot (``spx_gex_daily``'s fields)."""
    vix = (snapshot.get("vix") or {}).get("vix")
    return {
        "is_friday_close": _closes_its_week(asof_date),   # the column's name is older than the holiday rule (#3046)
        "spot": snapshot.get("current_level"),
        "net_dex": snapshot.get("net_dex"),
        # The UW greek-exposure sum (call_gex + put_gex), not dollars; the board's Net GEX and its deltas share
        # this unit, named "UW units" on the board (#2259 F1, owner's "A", 18 Dec 2026).
        "net_gex_oi": snapshot.get("net_gamma_total"),
        "net_vanna": snapshot.get("net_vanna"),
        "live_charm": snapshot.get("live_charm"),
        "vanna_at_spot": snapshot.get("vanna_at_spot"),
        "charm_live_sum": snapshot.get("charm_live_sum"),
        "matrix_gex": snapshot.get("matrix_gex"),
        "source_chip": snapshot.get("source_chip"),
        "regime": snapshot.get("regime"),
        "vix": vix,
        "source": day_source(snapshot),  # the 1D/1W deltas compare only days of one fetch (K6)
    }


def _record_history(snapshot: dict, asof_date: str) -> None:
    """Store the day's EOD GEX record (a Fetch only, F2). Every day is kept (D2)."""
    store.put_gex(asof_date, gex_record(snapshot, asof_date))


def _is_session(d) -> bool:
    """NYSE session test; outside the calendar table (1993-2028) only weekends are known."""
    try:
        return is_trading_day(d)
    except ValueError:
        return d.weekday() < 5


def _trading_days_before(today, days: int) -> list[str]:
    """The ``days`` NYSE sessions strictly before ``today``, oldest first."""
    from datetime import timedelta
    out: list[str] = []
    d = today - timedelta(days=1)
    while len(out) < days:
        if _is_session(d):
            out.append(d.isoformat())
        d -= timedelta(days=1)
    out.reverse()
    return out


def _missing_backfill_days(history: dict, today, days: int) -> list[str]:
    """Recent sessions (never ``today``) that have no history record yet."""
    return [day for day in _trading_days_before(today, days) if day not in history]


def _backfill_candidates(days: int) -> list[str]:
    """The last ``days`` sessions before today in New York, oldest first."""
    return _trading_days_before(today_ny(), days)


def _backfill_history(root: Path, uw, ticker: str,
                      asof_date: str, days: int = HISTORY_LOOKBACK_DAYS) -> None:
    """Backfill missing recent GEX days (idempotent, ~2 weeks).

    For each of the last ``days`` New York sessions before today without a history
    record, fetch a full snapshot (gex-levels + greek-exposure/strike + expiry + VIX)
    and record Net GEX. A day whose raw files are already complete is left alone.
    Short sleeps keep UW rate limits happy.
    """
    import time

    missing = _missing_backfill_days(_load_history(), today_ny(), days)
    if not missing:
        return

    from .snapshot import fetch_snapshot as _fs
    for day in missing:
        try:
            raw = _fs(uw, day, ticker=ticker, data_root=root / "staging",
                      mode="open_interest", fetch_all_expiries=True, overwrite=False)
            if raw is None:
                # A complete raw day is never overwritten, but its GEX row may be missing (a run that died
                # after the day was stored): rebuild it from the stored day, no network.
                raw = load_raw_day(day)
            effective = (raw.get("_meta") or {}).get("effective_date") or day
            snap = normalize_snapshot(with_store_inputs(raw, effective), effective, ticker=ticker,
                                      mode="open_interest")
            _record_history(snap, effective)
            time.sleep(0.2)
        except Exception as exc:  # noqa: BLE001 — best effort per day
            logger.warning("spx backfill %s skipped: %s", day, exc)
            continue


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _score_brier(asof_date: str) -> list[str]:
    """Score the recorded weeks whose target day has closed, from the stored SPX closes (F1).

    Returns the asof dates scored now; an empty list when the closes are not stored."""
    candles = store_reads.spx_candles(asof_date)
    closes = {r["date"]: float(r["close"]) for r in candles.get("rows") or [] if r.get("close") is not None}
    if not closes:
        return []
    scored = score_pending(closes)["scored"]
    if scored:
        logger.info("spx brier scored %d record(s): %s", len(scored), ", ".join(scored))
    return scored


def _load_prev_snapshot(root: Path, asof_date: str, source: str) -> dict | None:
    """The snapshot of the trading session before ``asof_date``, or None when that day is not stored or another source
    built it (``day_source``): two providers' levels are not one series, and an older day is no session change (#2833).

    The day's own snapshot file when there is one. A day the backfill stored (``_backfill_chain_history``) has none, so
    it is built from the board file, as a Refresh builds it; no network."""
    day = _trading_days_before(date.fromisoformat(asof_date), 1)[0]
    try:
        snapshot = json.loads((root / "parsed" / day / "snapshot.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        try:
            if not store.has_day(day):
                return None
            snapshot = _rebuilt(day)[1]
        except Exception as exc:  # noqa: BLE001 - the comparison is never worth the page
            logger.warning("spx: the session before %s could not be built: %s", asof_date, exc)
            return None
    return snapshot if day_source(snapshot) == source else None


def _export_chart(fig, chart_dir: Path, name: str, png: bool = True):
    """Write the chart's HTML (always) and PNG (``png=True``, a Fetch). Returns (html, png, fragment).

    The PNG export is the slow step (kaleido, ~3.5 s each); a Refresh passes ``png=False`` (#376).
    """
    if fig is None:
        return None, None, None
    html_path = chart_dir / f"{name}.html"
    fig.write_html(str(html_path), include_plotlyjs=False, full_html=True)
    fragment = fig.to_html(full_html=False, include_plotlyjs=False, config={"responsive": True})
    png_path = None
    if not png:
        return html_path, None, fragment
    try:
        png_path = chart_dir / f"{name}.png"
        fig.write_image(str(png_path))
    except Exception:  # noqa: BLE001 — kaleido may be unavailable
        png_path = None
    return html_path, png_path, fragment


def _historical_live_files(day: str) -> list[str]:
    """The live files (manifest ``as_of`` false) of a day fetched after a later session opened.

    Live files carry the value at fetch time whatever date was asked for (snapshot.LIVE_FILES),
    so in a backfilled or re-fetched past day they belong to a later session and the board shows
    them as "n/a (historical)" (SPX-7 option B). A later session counts from its 09:30 New York
    open: a day fetched in its own session, before the next open (a pre-open fallback to the
    previous session) or over a weekend keeps them. Unreadable manifests mark nothing.
    """
    from datetime import datetime, time as _time, timedelta, timezone
    from zoneinfo import ZoneInfo
    try:
        manifest = store.raw_manifest(day) or {}
        effective = date.fromisoformat(manifest.get("effective_date") or manifest.get("asof_date"))
        fetched = datetime.fromisoformat(str(manifest["api_snapshot_time"]).replace("Z", "+00:00"))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        logger.debug("spx manifest gives no fetch time for %s: %s", day, exc)
        return []
    if fetched.tzinfo is None:
        fetched = fetched.replace(tzinfo=timezone.utc)   # the snapshot stamps UTC (snapshot._utc_now)
    fetched = fetched.astimezone(ZoneInfo("America/New_York"))
    d = effective + timedelta(days=1)
    later_session = False
    while d <= fetched.date():
        if _is_session(d) and (d < fetched.date() or fetched.time() >= _time(9, 30)):
            later_session = True
            break
        d += timedelta(days=1)
    if not later_session:
        return []
    files = manifest.get("files") or {}
    return sorted(fn for fn, meta in files.items() if isinstance(meta, dict) and meta.get("as_of") is False)


def with_store_inputs(raw: dict, day: str) -> dict:
    """``raw`` with the inputs the market store holds for ``day`` (PR 3): the VIX family, the CFTC COT, the SPX
    closes of the window and the 0-1 DTE dollar gamma, each with its "not stored" marker (``store_reads.read_day``).

    Read at render time for the day rendered, so a Fetch and a later Refresh show the same thing; a raw day of an
    older Fetch that still holds vix_family.json, cftc_tff.json or ohlc_8wk.json is overridden by the store.
    """
    return {**raw, **store_reads.read_day(day)}


def build_day(raw: dict, requested_date: str, root: Path, ticker: str = TICKER,
              mode: str = "open_interest", update_latest: bool = True, record: bool = True,
              write_png: bool = True, builder_request: dict | None = None) -> dict:
    """Everything after the fetch: one raw day -> snapshot, charts, report, the latest pointer, the GEX record.

    Pure of the network, so Refresh runs it on a stored day. The day is filed under the raw day's
    effective date, never the requested one (a fallback session is not the requested day, G3).
    ``update_latest=False`` leaves the ``spx_meta`` latest pointer alone (rebuilding an older day).
    ``record=False`` leaves the Brier record and the GEX record alone: only a Fetch records the day,
    a Refresh never rewrites them (SPX-4, F2).
    ``write_png=False`` skips the PNG export (a Refresh, #376): PNGs a Fetch wrote stay on disk and
    keep their report reference, but the manifest records no sha256 for a PNG this run did not write.
    ``builder_request`` is what a Fetch queued for the builder (PR 3, A4); the board says so in one line.
    """
    asof_date = (raw.get("_meta") or {}).get("effective_date") or requested_date

    snapshot = normalize_snapshot(with_store_inputs(raw, asof_date), asof_date, ticker=ticker, mode=mode)
    snapshot["historical_live_files"] = _historical_live_files(asof_date)
    snapshot["builder_request"] = builder_request

    parsed_dir = root / "parsed" / asof_date
    parsed_dir.mkdir(parents=True, exist_ok=True)
    (parsed_dir / "snapshot.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, default=str, indent=2), encoding="utf-8")

    # Predictive scenario & directional engine payload (cache-first: the dashboard
    # serves this without any UW API call on Refresh Tab).
    (parsed_dir / "prediction.json").write_text(
        json.dumps(snapshot.get("prediction", {}), ensure_ascii=False, default=str, indent=2),
        encoding="utf-8")

    chart_dir = root / "charts" / asof_date
    kept_png = None
    if chart_dir.exists():
        if write_png:
            shutil.rmtree(chart_dir)
        else:                                      # keep the Fetch's PNGs, replace the rest
            for old in chart_dir.iterdir():
                if old.suffix != ".png":
                    old.unlink() if old.is_file() else shutil.rmtree(old)
            if (chart_dir / "position_map.png").exists():
                kept_png = chart_dir / "position_map.png"
    chart_dir.mkdir(parents=True, exist_ok=True)
    export = _export_chart if write_png else partial(_export_chart, png=False)
    # Three standalone charts: position map (candles+levels), tornado (Net GEX),
    # cumulative envelope (dealer-flow liquidity layer).
    fig = position_map.build(snapshot, include_tornado=False)
    html_path, png_path, frag = export(fig, chart_dir, "position_map")
    tornado_fig = build_tornado_fig(snapshot)
    tornado_html, tornado_png, tornado_frag = export(tornado_fig, chart_dir, "tornado")
    env_fig = position_map.build_envelope_fig(snapshot)
    env_html, env_png, env_frag = export(env_fig, chart_dir, "cumulative_envelope")

    report_dir = root / "reports" / asof_date
    report_dir.mkdir(parents=True, exist_ok=True)
    png_ref = str(png_path or kept_png) if (png_path or kept_png) else None
    prev_snapshot = _load_prev_snapshot(root, asof_date, day_source(snapshot))
    md = render_markdown(snapshot, chart_png=png_ref, prev_snapshot=prev_snapshot, data_root=root)
    html = render_html(snapshot, chart_png=png_ref, chart_html=frag, prev_snapshot=prev_snapshot,
                       tornado_html=tornado_frag, envelope_html=env_frag, data_root=root)
    (report_dir / "section.md").write_text(md, encoding="utf-8")
    (report_dir / "section.html").write_text(html, encoding="utf-8")

    # Brier scorecard: record this week's scenario probabilities (honest audit), Fetch only
    if record:
        try:
            _score_brier(asof_date)
            scenarios = build_scenarios(snapshot).get("scenarios", [])
            probs = {s["name"]: s["p"] for s in scenarios}
            record_probs(asof_date, probs, bands=scenario_bands(snapshot))
        except Exception as exc:  # noqa: BLE001 — scorecard is best-effort
            logger.warning("spx brier record failed: %s", exc)

    # Final audit manifest with SHA-256 of raw inputs (as stored in the board file) and rendered artifacts
    hashes = dict(store.raw_file_hashes(asof_date))
    for p in (html_path, png_path):
        if p and p.exists():
            hashes[p.name] = _sha256(p)

    manifest = {
        "ticker": ticker,
        "requested_date": requested_date,
        "effective_date": asof_date,
        "asof_date": asof_date,
        "first_session_date": snapshot.get("first_session_date"),
        "last_session_date": snapshot.get("last_session_date"),
        "api_snapshot_time": snapshot.get("api_snapshot_time"),
        "timezone": "America/New_York",
        "candle_source": snapshot.get("candle_source"),
        "spot_exposure_mode": mode,
        "charm_qualification": snapshot.get("charm_qualification"),
        "vanna_peaks": snapshot.get("vanna_peaks"),
        "regime": snapshot.get("regime"),
        "current_level": snapshot.get("current_level"),
        "spx_spot": snapshot.get("current_level"),
        "put_wall_vol": (snapshot.get("levels") or {}).get("put_wall_vol"),
        "call_wall_vol": (snapshot.get("levels") or {}).get("call_wall_vol"),
        "report_html": str(report_dir / "section.html"),
        "methodology_version": "1.0",
        # The market-store inputs this render read (PR 3): source, source_as_of and status, or "not stored".
        "input_sources": snapshot.get("store_inputs"),
        "sha256": hashes,
    }
    if update_latest:
        store.put_meta("latest", manifest)

    # EOD GEX record (daily Net GEX for the deltas and the calendar colours): a Fetch only, so a Refresh never
    # rewrites a stored day with today's code (F2).
    if record:
        try:
            _record_history(snapshot, asof_date)
        except Exception as exc:  # noqa: BLE001 — history is best-effort
            logger.warning("spx history record failed: %s", exc)

    return {
        "snapshot": snapshot,
        "latest": manifest,
        "fig": fig,
        "paths": {
            "raw": asof_date,
            "parsed": parsed_dir / "snapshot.json",
            "chart_html": html_path,
            "chart_png": png_path or kept_png,
            "report_md": report_dir / "section.md",
            "report_html": report_dir / "section.html",
        },
    }


def serves_from_disk(asof_date: str, data_root=None) -> bool:
    """True when :func:`run` rebuilds ``asof_date`` from the board file instead of fetching it (#179 D5):
    a date before today in New York whose raw day is stored."""
    return date.fromisoformat(asof_date) < today_ny() and store.has_day(asof_date)


def run(asof_date: str, data_root=None, token: str | None = None, mode: str = "open_interest",
        ticker: str = TICKER, fetch_all_expiries: bool = True, uw=None, force: bool = False,
        builder_request: dict | None = None) -> dict:
    """Run the full pipeline for one asof date; returns paths + snapshot.

    ``uw`` is the job's ``UWClient`` (the dashboard passes it, so its call accounting and breaker
    see these calls); without one a client is built from ``token`` or the configured key.

    A past date whose raw day is complete (it has its manifest) is rebuilt from disk with no
    network and its raw files are never rewritten (#179 D5, SPX-1): the day's live files can not
    be fetched again. ``force=True`` refetches it on purpose. Today, and a past date with no
    complete raw day, are fetched as before.
    """
    root = Path(data_root) if data_root else DATA_ROOT
    if not force and serves_from_disk(asof_date, root):
        return refresh(asof_date, data_root=root, ticker=ticker, mode=mode, builder_request=builder_request)
    if FETCH_SOURCE == "chain":
        return _run_chain(asof_date, root, ticker, mode, force, builder_request)
    if FETCH_SOURCE != "uw":
        # Only "uw" reaches the UW fetch; a mistyped value would fetch from UW and be stamped "+thetadata" (#2168).
        raise ValueError(f"RC_SPX_FETCH_SOURCE must be 'chain' or 'uw', not {FETCH_SOURCE!r}")
    if uw is None:
        tok = token if token is not None else UW_API_TOKEN
        if not tok:
            raise RuntimeError("UNUSUAL_WHALES_API_KEY not set")
        uw = UWClient(tok)
    elif not getattr(uw, "key", None):
        raise RuntimeError("UNUSUAL_WHALES_API_KEY not set")

    raw = fetch_snapshot(uw, asof_date, ticker=ticker, data_root=root / "staging", mode=mode,
                         fetch_all_expiries=fetch_all_expiries)
    # Only the newest stored day moves the latest pointer (spx_meta), which drives the global Regime badge (SPX-3).
    effective = (raw.get("_meta") or {}).get("effective_date") or asof_date
    newest = latest_stored_day(root)
    result = build_day(raw, asof_date, root, ticker=ticker, mode=mode,
                       update_latest=newest is None or effective >= newest, builder_request=builder_request)
    result["fetched"] = True                    # a Fetch built this day (the runner records its result history)

    # Backfill of missing recent GEX history days (idempotent, ~2 weeks) comes last: it is
    # many UW calls and the requested report must not wait for, or fail on, them.
    try:
        _backfill_history(root, uw, ticker, result["latest"]["asof_date"])
    except Exception as exc:  # noqa: BLE001 — backfill is best-effort
        logger.warning("spx history backfill failed: %s", exc)
    return result


def _run_chain(asof_date: str, root: Path, ticker: str, mode: str, force: bool,
               builder_request: dict | None) -> dict:
    """A Fetch from the stored ThetaData chain (#2014 step 1.9): the newest session on or before ``asof_date`` the
    chain holds is stored as a marker day (owner's K1) and built. No provider is called."""
    found = chain_day.newest_session(date.fromisoformat(asof_date))
    if found is None:
        raise SnapshotError(f"the {chain_day.SOURCE} chain holds no session on or before {asof_date} (looked back "
                            f"{chain_day.LOOK_BACK_SESSIONS} sessions); nothing to build. The Fetch has asked for the "
                            f"chain, which a session has after 17:20 New York, and the next options build stores it")
    session, rows = found
    effective = session.isoformat()
    if not force and effective != asof_date and serves_from_disk(effective, root):
        return refresh(effective, data_root=root, ticker=ticker, mode=mode, builder_request=builder_request)
    _store_chain_day(session, rows, asof_date)
    newest = latest_stored_day(root)
    try:                                   # before the build: the page compares with the session before (#2833)
        _backfill_chain_history(ticker, but=effective)
    except Exception as exc:  # noqa: BLE001 — backfill is best-effort
        logger.warning("spx history backfill failed: %s", exc)
    result = build_day(load_raw_day(effective), asof_date, root, ticker=ticker, mode=mode,
                       update_latest=newest is None or effective >= newest, builder_request=builder_request)
    result["fetched"] = True
    return result


def _store_chain_day(session: date, rows: list[dict], requested: str) -> None:
    """Store ``session`` as a marker day of the chain (owner's K1): its manifest, no answer files."""
    spot = next((float(r["spot"]) for r in rows if r.get("spot") is not None), None)
    oi_date = next((r.get("oi_date") for r in rows if r.get("oi_date") is not None), None)
    store.put_raw_day(session.isoformat(), chain_day.manifest(session, requested, spot, oi_date), {})


def _backfill_chain_history(ticker: str, days: int = HISTORY_LOOKBACK_DAYS, but: str | None = None) -> None:
    """Record the Net GEX of missing recent sessions the chain holds (the store-only twin of ``_backfill_history``):
    such a session is stored as a marker day unless a day is stored already. No provider is called. ``but`` is the day
    the Fetch builds itself, whose record that build writes."""
    for day in _missing_backfill_days(_load_history(), today_ny(), days):
        if day == but:
            continue
        try:
            if not store.has_day(day):
                rows = chain_day.chain(date.fromisoformat(day))
                if not rows:
                    continue
                _store_chain_day(date.fromisoformat(day), rows, day)
            raw = load_raw_day(day)
            effective = (raw.get("_meta") or {}).get("effective_date") or day
            _record_history(normalize_snapshot(with_store_inputs(raw, effective), effective, ticker=ticker,
                                               mode="open_interest"), effective)
        except Exception as exc:  # noqa: BLE001 — best effort per day
            logger.warning("spx backfill %s skipped: %s", day, exc)


#: The GEX fields that follow the day's spot; ``recompute_gex`` rewrites these, only when the spot moved, and ``vix``.
SPOT_FIELDS = ("spot", "regime", "source_chip", "vanna_at_spot")


def _rebuilt(day: str, ticker: str = TICKER) -> tuple[str, dict, dict]:
    """``(effective date, snapshot, GEX record)`` of a stored raw day, rebuilt as a Fetch builds it (no network)."""
    raw = load_raw_day(day)
    effective = (raw.get("_meta") or {}).get("effective_date") or day
    snap = normalize_snapshot(with_store_inputs(raw, effective), effective, ticker=ticker, mode="open_interest")
    return effective, snap, gex_record(snap, effective)


def _differs(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(float(a) - float(b)) > 1e-6 * max(1.0, abs(float(a)), abs(float(b)))
    return a != b


def recompute_gex(days: list[str] | None = None, apply: bool = False, ticker: str = TICKER) -> dict:
    """Repair stored GEX rows of UW-era days from their raw days (#2342 "B: kapanışa çek", #2156); dry run unless
    ``apply``. No network.

    A Fetch writes a day's row and a Refresh never does (F2); this is the one operator-run exception, at a deploy
    after a backup. On a day whose stored close or VIX is its own: the spot fields (``SPOT_FIELDS``) follow the
    close and ``vix`` the stored VIX. A stored raw day with no row gets a whole row, but only once its close is
    stored. Chain days are reported, never written. Every other differing field is only reported (``drift``), and a
    NULL never replaces a value. ``days`` limits the run to those days."""
    stored = store.gex_days()
    out: dict = {"status": "applied" if apply else "dry_run", "rows_before": len(stored), "changed": {},
                 "added": [], "drift": {}, "skipped": {}, "chain_days": []}
    for day in store.stored_days() if days is None else dict.fromkeys(days):
        try:
            effective, snap, new = _rebuilt(day, ticker)
        except Exception as exc:  # noqa: BLE001 - one bad day must not stop the rest
            out["skipped"][day] = f"rebuild failed: {exc}"
            continue
        old = stored.get(effective)
        own_close = next((c["close"] for c in snap.get("candles") or []
                          if c.get("date") == effective and c.get("close") is not None), None)
        if new.get("source") == "chain" or (old or {}).get("source") == "chain":
            out["chain_days"].append({"day": effective, "stored_spot": (old or {}).get("spot"),
                                      "stored_source": (old or {}).get("source"), "close": own_close})
            continue
        # One tolerance for every spot test (_differs), the same as F4's in normalize.
        close_on_day = own_close is not None and not _differs(new.get("spot"), own_close)
        vix_on_day = ((snap.get("store_inputs") or {}).get("vix") or {}).get("obs_date") == effective
        if old is None:
            if not close_on_day:
                out["skipped"][effective] = "no GEX row and no stored close of the day"
                continue
            row = {**new, "vix": new.get("vix") if vix_on_day else None}
            out["added"].append(effective)
        else:
            # The spot fields move only with the spot itself; a field today's code computes differently on a day whose
            # spot was right stays as its Fetch wrote it (F2), and is reported as drift.
            spot_moved = close_on_day and (old.get("spot") is None or _differs(old["spot"], own_close))
            fields = (SPOT_FIELDS if spot_moved else ()) + (("vix",) if vix_on_day else ())
            replaced = {k: new.get(k) for k in fields if new.get(k) is not None and _differs(old.get(k), new.get(k))}
            drift = {k: [old.get(k), new.get(k)] for k in store.GEX_FIELDS
                     if k not in replaced and k != "source" and _differs(old.get(k), new.get(k))}
            if drift:
                out["drift"][effective] = drift
            if not replaced:
                continue
            out["changed"][effective] = {k: [old.get(k), v] for k, v in replaced.items()}
            row = {**old, **replaced}
        if apply:
            store.put_gex(effective, row)
    out["rows_after"] = len(store.gex_days()) if apply else out["rows_before"] + len(out["added"])
    return out


def latest_stored_day(root: Path | None = None) -> str | None:
    """The newest stored raw day (a complete fetch), or None. ``root`` is ignored (the day is in the board file)."""
    return store.latest_day()


def refresh(day: str | None = None, data_root=None, ticker: str = TICKER,
            mode: str = "open_interest", builder_request: dict | None = None) -> dict | None:
    """Rebuild a stored day's snapshot, charts and report from the board file with no network.

    ``day`` defaults to the newest stored raw day. Returns the same dict as :func:`run`, or None
    when there is no stored day to rebuild. The raw day, the Brier record and the GEX record are never written.
    """
    root = Path(data_root) if data_root else DATA_ROOT
    day = day or latest_stored_day(root)
    if day is None:
        return None
    raw = load_raw_day(day)
    return build_day(raw, day, root, ticker=ticker, mode=mode,
                     update_latest=(day == latest_stored_day(root)), record=False, write_png=False,
                     builder_request=builder_request)
