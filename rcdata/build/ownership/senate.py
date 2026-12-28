"""``senate/ptr``: the stock trades senators report, one row per transaction of a Periodic Transaction Report (PTR),
from the Senate's eFD search (G1 of #1435, #1616; the House leg is ``house/ptr``).

eFD answers only a US address that has accepted its prohibition agreement, so every request goes through
``RC_SENATE_PROXY`` (default ``http://127.0.0.1:8888``: the isolated VPN container on homesrv, home-server
``life-vpn-us``) on a session of its own: ``GET /search/home/`` for the form's CSRF token, ``POST`` it back with
``prohibition_agreement=1`` (avo accepted the agreement, 29 Nov 2026), then ``POST /search/report/data/`` pages of
at most 100 PTRs (report type 11, senators and former senators) filed in the year, and ``GET
/search/view/ptr/<id>/`` for each electronic report's HTML table. A ``/search/view/paper/`` report is a scan: it is
listed with status ``paper`` and never asked. Measured 30 Nov 2026 through a New York address: 149 PTRs in 2026, a
plain HTTP client passes (no browser), an address in Akamai's VPN lists gets 403 at the agreement.

The table parser is adapted from anabolic-capital/congress-trades (``congress_trades.py`` at ``4800335``,
``parse_senate_ptr``; MIT, Copyright (c) 2026 Anabolic Capital; ``THIRD-PARTY-NOTICES.md``); amounts and dates are
read as ``house`` reads them. Paced like ``house`` (politeness: eFD publishes no limit), at most ``MAX_REPORTS`` a
daily run, none on a backfill, which also types every year of its range again from raw.

Raw: ``raw/senate/ptr/<year>.search.json`` (the year's search rows) and ``raw/senate/ptr/<year>/<id>.html``, each
with a ``.meta.json``. Parquet: ``parquet/senate/ptr/year=<year>/part-0.parquet``. Served: ``senate_ptr``, a row per
transaction (``status = ok``) or one row for a report with none (``paper``, ``missing``, ``no_transaction``); the
ticker the report writes named by the spine on the transaction's day. 5 U.S.C. §13107 forbids commercial use.
"""
from __future__ import annotations

import html
import json
import os
import re
import time
from datetime import date
from pathlib import Path

import duckdb
import httpx

from ....core import calendar
from .. import base
from ..spine.stage import partitions
from . import KIND, common, house

NAME = "senate/ptr"
TABLE = "senate_ptr"
PROVIDER = "senate"
BASE = "https://efdsearch.senate.gov"
HOME = BASE + "/search/home/"
DATA = BASE + "/search/report/data/"
PROXY = "http://127.0.0.1:8888"
PAGE = 100                # the most eFD answers a page
PER_MINUTE = 15           # politeness: eFD publishes no limit; at 30 Akamai refused the 58th report (1 Dec 2026)
REFUSED_WAIT_S = 60.0     # a refused request waits this long, agrees again and asks once more
MAX_REPORTS = 150         # a daily run's share; a backfill has none
META_SUFFIX = ".meta.json"
SCHEMA = [("report_id", "TEXT"), ("year", "INTEGER"), ("filer_name", "TEXT"), ("office", "TEXT"),
          ("filing_date", "DATE"), ("status", "TEXT"), ("line", "INTEGER"), ("owner", "TEXT"),
          ("asset_name", "TEXT"), ("asset_type", "TEXT"), ("symbol", "TEXT"), ("source_symbol", "TEXT"),
          ("txn_type", "TEXT"), ("txn_type_raw", "TEXT"), ("transaction_date", "DATE"),
          ("amount_range", "TEXT"), ("amount_min", "DOUBLE"), ("amount_max", "DOUBLE"), ("comment", "TEXT"),
          ("url", "TEXT"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
SERVED = SCHEMA[:12] + [("ticker", "TEXT"), ("ticker_source", "TEXT")] + SCHEMA[12:] + [("source", "TEXT")]
NAMING = common.BY_SYMBOL._replace(date="transaction_date")
OWNERS = {"self": "self", "spouse": "spouse", "joint": "joint", "child": "dependent", "dependent child": "dependent"}
TYPES = {"purchase": "buy", "sale (full)": "sell", "sale": "sell", "sale (partial)": "sell_partial",
         "exchange": "exchange"}


def raw_dir() -> Path:
    return base.raw_root() / "senate" / "ptr"


def parquet_dir() -> Path:
    return base.parquet_root() / "senate" / "ptr"


def search_path(year: int) -> Path:
    return raw_dir() / f"{year}.search.json"


def report_path(year: int, report_id: str) -> Path:
    return raw_dir() / str(year) / f"{report_id}.html"


def _meta(raw: Path) -> Path:
    return raw.with_name(raw.name + META_SUFFIX)


def _text(cell: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", cell or ""))).strip()


def parse_search(rows: list) -> list[dict]:
    """The filings of the search's rows (``[first, last, office, link, filed]``), paper ones marked."""
    out = []
    for row in rows:
        m = re.search(r'href="(/search/view/([a-z]+)/([^/"]+)/?)"', row[3] if len(row) > 4 else "")
        if not m:
            continue
        out.append({"report_id": m[3], "kind": m[2], "path": m[1], "filer_name": f"{_text(row[0])} {_text(row[1])}",
                    "office": _text(row[2]) or None, "filing_date": house._day(row[4])})
    return out


def parse_ptr(page: str) -> list[dict]:
    """The transactions of an electronic PTR page, in the report's order."""
    body = re.search(r"<tbody[^>]*>(.*?)</tbody>", page, re.S | re.I)
    if not body:
        return []
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body[1], re.S | re.I):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)
        if len(cells) < 8:
            continue
        # The asset cell may carry a muted <div> with a bond's coupon and maturity or an option's terms.
        detail = re.search(r'<div[^>]*class="[^"]*text-muted[^"]*"[^>]*>(.*?)</div>', cells[4], re.S | re.I)
        asset = _text(re.sub(r"<div.*?</div>", " ", cells[4], flags=re.S | re.I))
        if detail and _text(detail[1]):
            asset = f"{asset} ({_text(detail[1])})"
        ticker, raw_type, comment = _text(cells[3]), _text(cells[6]), _text(cells[8]) if len(cells) > 8 else ""
        amount, lo, hi = house.parse_amount(_text(cells[7]))
        out.append({"transaction_date": house._day(_text(cells[1])),
                    "owner": OWNERS.get(_text(cells[2]).lower(), _text(cells[2]).lower() or None),
                    "source_symbol": ticker.upper() if ticker not in ("", "--") else None,
                    "asset_name": asset or None, "asset_type": _text(cells[5]) or None,
                    "txn_type": TYPES.get(raw_type.lower()), "txn_type_raw": raw_type or None,
                    "amount_range": amount, "amount_min": lo, "amount_max": hi,
                    "comment": comment if comment not in ("", "--") else None})
    return out


def report_rows(filing: dict, page: str | None, url: str) -> list[dict]:
    """The rows of one PTR: its transactions, or one row saying why it has none."""
    head = {k: filing[k] for k in ("report_id", "year", "filer_name", "office", "filing_date")} | {"url": url}
    if filing["kind"] == "paper":
        return [{**head, "status": "paper"}]
    if page is None:
        return [{**head, "status": "missing"}]
    txns = parse_ptr(page)
    if not txns:
        return [{**head, "status": "no_transaction"}]
    return [{**head, **t, "status": "ok", "line": i, "symbol": common.norm_symbol(t["source_symbol"]) or None}
            for i, t in enumerate(txns, 1)]


class Refused(base.SourceError):
    """eFD's edge (Akamai) said 403, or the request never got an answer through the VPN proxy: a refusal that passes,
    not a report that is gone (measured 1 Dec 2026: the refused report answered 200 a minute later, and a run cut by a
    ConnectError finished on the next request, #1634)."""


class SearchRefused(Refused):
    """The year's search itself was refused twice: the run knows nothing about new filings (#3195)."""


class Session:
    """One eFD session through the proxy: the agreement accepted once, every request paced and counted."""

    def __init__(self, ctx: base.RunContext):
        self.ctx = ctx
        proxy = os.environ.get("RC_SENATE_PROXY", PROXY) or None
        self.http = httpx.Client(proxy=proxy, timeout=60, follow_redirects=True,
                                 headers={"User-Agent": base.user_agent()})
        self.pacer = base.Pacer(PER_MINUTE, 60.0, clock=ctx.clock, sleep=ctx.sleep)
        self.agreed = False

    def _send(self, method: str, url: str, **kw) -> httpx.Response:
        self.ctx.check_cap(PROVIDER)
        self.pacer.wait()
        self.ctx.count(PROVIDER, calls=1, logged=True)
        try:
            r = self.http.request(method, url, **kw)
        except httpx.HTTPError as e:
            raise Refused(f"senate {url}: {type(e).__name__}", transport=True) from e
        if r.status_code == 403:
            raise Refused(f"senate {url}: HTTP 403", status=403)
        if r.status_code >= 400 and r.status_code != 404:
            raise base.SourceError(f"senate {url}: HTTP {r.status_code}", status=r.status_code)
        return r

    def agree(self) -> None:
        r = self._send("GET", HOME)
        m = re.search(r'name="csrfmiddlewaretoken"\s+value="([^"]+)"', r.text)
        if not m:
            raise base.SourceError("senate: no agreement form on the home page")
        r = self._send("POST", HOME, data={"prohibition_agreement": "1", "csrfmiddlewaretoken": m[1]},
                       headers={"Referer": HOME})
        if "agreement_form" in r.text:
            raise base.SourceError("senate: the agreement was not accepted")
        self.agreed = True

    def search(self, year: int) -> list:
        """Every search row of the PTRs filed in ``year``."""
        if not self.agreed:
            self.agree()
        rows, start = [], 0
        while True:
            csrf = self.http.cookies.get("csrftoken") or ""
            r = self._send("POST", DATA, headers={"Referer": BASE + "/search/", "X-CSRFToken": csrf}, data={
                "start": str(start), "length": str(PAGE), "report_types": "[11]", "filer_types": "[1,5]",
                "submitted_start_date": f"01/01/{year} 00:00:00", "submitted_end_date": f"12/31/{year} 23:59:59",
                "candidate_state": "", "senator_state": "", "office_id": "", "first_name": "", "last_name": "",
                "order[0][column]": "4", "order[0][dir]": "asc", "csrfmiddlewaretoken": csrf})
            try:
                page = r.json()
            except ValueError as e:
                raise base.SourceError("senate search: the answer is not JSON (the session lapsed?)") from e
            got = page.get("data") or []
            rows += got
            start += len(got)
            if not got or start >= int(page.get("recordsTotal") or 0):
                return rows

    def report(self, path: str) -> str | None:
        try:
            r = self._send("GET", BASE + path)
        except Refused:
            self.ctx.sleep(REFUSED_WAIT_S)
            self.agree()
            r = self._send("GET", BASE + path)       # a second refusal ends the year's asking (``SenatePtr._ask``)
        if r.status_code == 404:
            return None
        if "agreement_form" in r.text:          # the session lapsed: agree again, once
            self.agree()
            r = self._send("GET", BASE + path)
        return r.text


class SenatePtr:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables = (TABLE,)
    feeds: tuple[str, ...] = ()       # it serves its own table; no 13F table is built from its rows
    cadence = "daily"
    starts_by_hand = True             # the first run is the server thread's, after a backup

    def default_as_of(self) -> date:
        return calendar.today_ny()

    @staticmethod
    def _session(ctx: base.RunContext) -> Session:
        if NAME + ":session" not in ctx.pending:
            ctx.pending[NAME + ":session"] = Session(ctx)
        return ctx.pending[NAME + ":session"]

    def _year(self, ctx: base.RunContext, year: int, limit: int | None) -> Path | None:
        """Search the year and ask its electronic PTRs not yet stored (at most ``limit``); the search's raw file
        when the year has something new to type, else None."""
        s = self._session(ctx)
        try:
            rows = s.search(year)
        except Refused:
            ctx.sleep(REFUSED_WAIT_S)
            s.agreed = False
            try:
                rows = s.search(year)
            except Refused as e:
                raise SearchRefused(str(e), status=e.status, transport=e.transport) from e
        raw = search_path(year)
        body = json.dumps(rows).encode()
        changed = not raw.exists() or base.read_raw(raw) != body
        if changed:
            base.write_raw_json(_meta(raw), {"year": year, "fetched_at": time.time(), "run_id": ctx.run_id})
            base.write_raw(raw, body)
        asked = ctx.pending.setdefault(NAME + ":asked", [0])
        for f in parse_search(rows):
            if f["kind"] != "ptr" or report_path(year, f["report_id"]).exists():
                continue
            if limit is not None and asked[0] >= limit:
                ctx.pending[NAME + ":more"] = True
                break
            asked[0] += 1
            page = s.report(f["path"])
            if page is None:
                continue
            path = report_path(year, f["report_id"])
            base.write_raw_json(_meta(path), {"report_id": f["report_id"], "fetched_at": time.time(),
                                              "run_id": ctx.run_id, "url": BASE + f["path"]})
            base.write_raw(path, page.encode())
            changed = True
        return raw if changed else None

    def _ask(self, ctx: base.RunContext, years, limit: int | None) -> list[Path]:
        """The years' raw files with something new, in order; a report's second refusal stops the asking of its year
        and keeps what the run stored, so the next run goes on from there instead of failing with nothing typed. The
        next year is still searched (#3207): a site that refuses everything refuses that search too. A search that
        does not answer fails the run: it is not a check that found nothing (#3195)."""
        out = []
        for year in years:
            try:
                raw = self._year(ctx, year, limit)
            except SearchRefused:
                raise
            except Refused as e:
                ctx.notes.append(f"senate {year}: refused twice ({e}); the rest waits for the next run")
                ctx.pending[NAME + ":more"] = True
                ctx.pending.setdefault(NAME + ":refused", []).append(year)
                if search_path(year).exists():
                    out.append(search_path(year))
                continue
            if raw is not None:
                out.append(raw)
        return out

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        years = [as_of.year - 1, as_of.year] if as_of.month == 1 else [as_of.year]
        try:
            return self._ask(ctx, years, MAX_REPORTS)
        except base.SourceError:
            self._type_stored(ctx, years)
            raise

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        years = range((start or end).year, end.year + 1)
        try:
            self._ask(ctx, years, None)
        except base.SourceError:
            self._type_stored(ctx, years)
            raise
        self._type_stored(ctx, years)
        if refused := ctx.pending.get(NAME + ":refused"):       # no daily run asks an old year again (#3207)
            raise base.SourceError(f"senate: a report of {', '.join(map(str, refused))} was refused twice, the rest of "
                                   "that year was not asked; run the backfill again")

    def _type_stored(self, ctx: base.RunContext, years) -> None:
        """Type the years' raw files again, new or not. A failed run does it too: what it stored reads as unchanged
        the next time, so an old year's new report would stay untyped (#3195)."""
        self.to_parquet_all(ctx, [search_path(y) for y in years if search_path(y).exists()])

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for raw in raws:
            meta = base.read_raw_json(_meta(raw))
            year, rows, counts = meta["year"], [], {}
            for f in parse_search(json.loads(base.read_raw(raw))):
                path = report_path(year, f["report_id"])
                page = base.read_raw(path).decode() if path.exists() else None
                page_meta = base.read_raw_json(_meta(path)) if page is not None else meta
                for r in report_rows({**f, "year": year}, page, BASE + f["path"]):
                    counts[r["status"]] = counts.get(r["status"], 0) + 1
                    rows.append({**r, "fetched_at": page_meta["fetched_at"], "run_id": page_meta["run_id"]})
            ctx.notes.append(f"senate {year}: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", SCHEMA, rows)
                out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY filing_date, report_id, line",
                                              parquet_dir() / f"year={year}" / "part-0.parquet"))
            finally:
                con.close()
        return out

    dirty_keyed = True

    def dirty(self, ctx: base.RunContext):
        return common.keyed_dirty(ctx, self, "year")

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return {TABLE: common.build_keyed(ctx, con, NAME, TABLE, SERVED, partitions(parquet_dir(), "year"),
                                          "year", "filing_date, report_id, line", NAMING)}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        added, removed = base.compare_with_live(con, KIND, TABLE, ["report_id", "line", "status", "transaction_date"])
        newest = con.execute(f"SELECT max(filing_date) FROM {TABLE}").fetchone()[0]
        out = {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
               "source_as_of": (newest or ctx.as_of or self.default_as_of()).isoformat(),
               "rows": common.count(con, TABLE), "added": added, "removed": removed}
        if ctx.pending.get(NAME + ":more") and ctx.as_of is not None:
            out["next_check_due"] = ctx.as_of.isoformat()
        return out


DATASET = SenatePtr()
