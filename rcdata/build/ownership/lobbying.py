"""``lda/lobbying``: what companies report spending on lobbying the US government, from the quarterly LD-2 reports the
Senate Office of Public Records publishes at LDA.gov (#1864; avo 22 Dec 2026, option C).

``GET /api/v1/filings/`` lists a quarter's filings, 25 a page, with no key (15 requests a minute, we send 14; 120 with a
registered key, https://lda.gov/api/tos/). The list is asked in posting order, so a new filing lands on the last page
and full pages do not move: a run goes on from the stored pages. It asks the last full one again, because a withdrawn
filing pulls the rest up; then the quarter is read again from its first page. A stopped run loses nothing. One quarter
is about 1,100 pages, 80 minutes; a daily run asks at most :data:`MAX_PAGES` over the newest :data:`QUARTERS` quarters,
a backfill has no limit.

Raw: ``raw/lda/lobbying/<quarter>/page-<nnnn>.json.gz``, each page as the API sent it, with its ``.meta.json``.
Parquet: ``parquet/lda/lobbying/quarter=<yyyy>q<n>/part-0.parquet``, one row per quarterly report, termination or
amendment. A registration (``RR``, ``RA``) reports no money and is left out. ``Y`` at the end of a type says "no
activity", but some of those carry an amount, so it is no filter.

``effective``: an amendment is a whole new report, so of the filings of one registrant for one client in one quarter
the newest counts and the others are kept beside it.

``whole``: false on every row of a quarter whose last stored page has a next one, or that lacks a page or more of the
listed filings: a run stopped before the end of the list, so a company's reports can be missing and the reader marks
the quarter not complete. A smaller difference is the source's own (:data:`COUNT_ISSUE`).

**The amounts.** A company that lobbies through its own staff reports ``expenses``, and those already hold what it paid
to outside firms (LD-2 instructions, line 13: "include all payments to third parties for lobbying activities"). An
outside firm reports its ``income`` from the client. So the two are never added; the reader picks one
(``module_sec_13f.report.lobbying_view``).

**The names.** LDA gives a client's name and no ticker. :func:`client_key` cleans it, :data:`ALIASES` names the large
filers whose reporting company is not the listed one, and any other key takes a ticker only when it equals the cleaned
name of exactly one company of the spine. Everyone else (associations, cities, private firms) stays, unnamed. A client
written "FIRM ON BEHALF OF X" is a subcontract: the firm that hired the filer reports that money too, so X is not named.

LDA's terms ask a user to give the retrieval date and to say that the Senate Office of Public Records "cannot vouch for
the data or analyses derived from these data after the data have been retrieved from LDA.gov".
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime
from pathlib import Path

import duckdb

from ....core import calendar
from ....core.biotech.sponsor import normalise_sponsor
from ... import retried_issues
from .. import base, ticker_history
from ..spine.stage import partitions
from . import KIND, common

NAME = "lda/lobbying"
TABLE = "lobbying_filing"
PROVIDER = "lda"
URL = "https://lda.gov/api/v1/filings/"
PAGE_SIZE = 25                        # the API's own maximum
QUARTERS = 8
MAX_PAGES = 200                       # 14 minutes at 14 a minute
PERIODS = ("first_quarter", "second_quarter", "third_quarter", "fourth_quarter")
REPORT = re.compile(r"^(Q[1-4]|[1-4][TA@])Y?$")
COUNT_ISSUE = "filings_missing"

SCHEMA = [("filing_uuid", "TEXT"), ("quarter", "TEXT"), ("filing_type", "TEXT"), ("registrant_id", "BIGINT"),
          ("registrant_name", "TEXT"), ("client_id", "BIGINT"), ("client_name", "TEXT"), ("client_key", "TEXT"),
          ("self_filed", "BOOLEAN"), ("income", "DOUBLE"), ("expenses", "DOUBLE"), ("posted", "DATE"),
          ("dt_posted", "TEXT"), ("effective", "BOOLEAN"), ("whole", "BOOLEAN"), ("url", "TEXT"),
          ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
SERVED = SCHEMA + [("ticker", "TEXT"), ("ticker_source", "TEXT"), ("source", "TEXT")]

# How a client's name became a ticker (``ticker_source``).
BY_ALIAS, BY_NAME = "lda:alias", "lda:name"
#: ``client_key`` -> ticker, for a large filer whose reporting company is not the listed one (read from the filings
#: of 2026 Q3: every one of $400,000 or more and a sample of the rest), or whose name two listed companies share
#: (Target, Toro). None blocks a name that would match the wrong company.
ALIASES: dict[str, str | None] = {
    "accenture llp": "ACN", "alaska airlines": "ALK", "allstate insurance": "ALL", "altria client services": "MO",
    "amazoncom services": "AMZN", "american honda motor": "HMC", "anheuser busch companies": "BUD", "asml us": "ASML",
    "astrazeneca pharmaceuticals": "AZN", "at and t services": "T", "beone medicines usa": "ONC",
    "berkshire hathaway energy": "BRK-B", "blackrock funds services": "BLK", "blue owl capital": "OWL",
    "bp america": "BP", "charter communications operating": "CHTR", "chevron usa": "CVX", "chubb ina": "CB",
    "citigroup washington": "C", "cognizant technology solutions us": "CTSH", "coinbase": "COIN",
    "consolidated edison company of new york": "ED", "constellation energy generation": "CEG",
    "corteva agriscience": "CTVA", "d wave government": "QBTS", "disney worldwide services": "DIS",
    "dow chemical": "DOW", "duke energy business services": "DUK", "elbit systems of america": "ESLT",
    "energy transfer partners": "ET", "entergy services": "ETR", "exelon business services": "EXC",
    "exxon mobil": "XOM", "fresenius medical care north america": "FMS", "ge vernova international": "GEV",
    "general dynamics land systems": "GD", "general mills services": "GIS", "globalfoundries us": "GFS",
    "google client services": "GOOGL", "h and r block management llc a subsidiary of h and r block": "HRB",
    "honeywell": "HON", "honeywell aerospace us": "HONA", "honeywell technologies": "HON",
    "international paper": "IP", "jackson national life insurance": "JXN",
    "johnson and johnson services": "JNJ", "live oak bank": "LOB", "lyondell chemical": "LYB",
    "mastercard worldwide": "MA", "molson coors beverage company usa": "TAP", "national grid usa": "NGG",
    "northrop grumman systems": "NOC", "oracle america": "ORCL", "pacific gas and electric": "PCG",
    "paramount global": "SKYD", "paramount skydance": "SKYD", "parker meggitt": "PH", "pmi us corporate services": "PM",
    "polaris industries": "PII", "rai services": "BTI", "rio tinto services": "RIO", "rocket lab usa": "RKLB",
    "sanofi us services": "SNY", "santander holdings usa": "SAN", "sap america": "SAP", "shell usa": "SHEL",
    "spotify usa": "SPOT", "state street bank and trust": "STT", "sylvamo north america": "SLVM", "t mobile": "TMUS",
    "t mobile usa": "TMUS", "takeda pharmaceuticals america": "TAK", "targa resources partners": "TRGP",
    "target": "TGT", "toro": "TTC", "toyota motor north america": "TM", "transcanada pipelines": "TRP",
    "travelers cos": "TRV", "ubs": "UBS", "union pacific railroad": "UNP", "ups": "UPS", "us bancorp": "USB",
    "venture global lng": "VG", "w r berkley": "WRB", "waste connections us": "WCN", "waymo": "GOOGL",
}

#: The aliases' tickers were read on filings of that quarter: a symbol its company gave up earlier is another's.
ALIASES_READ = date(2026, 7, 1)

_PARENS = re.compile(r"\([^()]*\)?")
_TAIL = re.compile(r"[\s,/]+(?:D/?B/?A\b|F/?K/?A\b|FORMERLY\b|"
                   r"(?:AND|&) (?:ITS |VARIOUS |ALL )*(?:SUBSIDIAR|AFFILIATE)).*$")


def client_key(name: str | None) -> str:
    """A client's name as compared with the spine's: without what stands in brackets, a former or trading name and
    "and its subsidiaries", then cleaned as every company name is (``normalise_sponsor``)."""
    text = re.sub(r"\s+", " ", _PARENS.sub(" ", str(name or "").upper())).strip()
    return normalise_sponsor(_TAIL.sub("", text))


def quarter_of(day: date) -> str:
    return f"{day.year}q{(day.month + 2) // 3}"


def ended_quarters(as_of: date, n: int = QUARTERS) -> list[str]:
    """The ``n`` newest quarters that ended before ``as_of``, newest first."""
    year, q = as_of.year, (as_of.month + 2) // 3
    out = []
    for _ in range(n):
        year, q = (year, q - 1) if q > 1 else (year - 1, 4)
        out.append(f"{year}q{q}")
    return out


def raw_dir(quarter: str) -> Path:
    return base.raw_root() / "lda" / "lobbying" / quarter


def parquet_dir() -> Path:
    return base.parquet_root() / "lda" / "lobbying"


def page_path(quarter: str, page: int) -> Path:
    return raw_dir(quarter) / f"page-{page:04d}.json.gz"


def _number(raw: Path) -> int:
    return int(raw.name[5:].split(".")[0])


def pages(quarter: str) -> list[Path]:
    """The quarter's stored pages, in order."""
    return sorted(raw_dir(quarter).glob("page-*.json.gz"), key=_number)


def _reread_path(quarter: str) -> Path:
    return raw_dir(quarter) / "reread.json"


def _reread(quarter: str) -> dict:
    """``page``: where a second reading of the quarter goes on (None: none is under way). ``gap``: the difference
    between stored and listed filings that last asked for one, so a gap that stays asks once."""
    path = _reread_path(quarter)
    return base.read_raw_json(path) if path.exists() else {"page": None, "gap": 0}


def _ids(results: list[dict]) -> set[str]:
    return {f["filing_uuid"] for f in results}


def _meta(raw: Path) -> Path:
    return raw.with_name(raw.name.split(".")[0] + ".meta.json")


def _money(value) -> float | None:
    return None if value in (None, "") else float(value)


def filing_rows(results: list[dict], quarter: str) -> list[dict]:
    """The quarterly reports of one page, typed; a registration is no report."""
    out = []
    for f in results:
        if not REPORT.match(f["filing_type"]):
            continue
        registrant, client = f["registrant"], f["client"]
        out.append({"filing_uuid": f["filing_uuid"], "quarter": quarter, "filing_type": f["filing_type"],
                    "registrant_id": registrant["id"], "registrant_name": registrant["name"],
                    "client_id": client["id"], "client_name": client["name"], "client_key": client_key(client["name"]),
                    "self_filed": bool(client["client_self_select"]), "income": _money(f["income"]),
                    "expenses": _money(f["expenses"]), "posted": date.fromisoformat(f["dt_posted"][:10]),
                    "dt_posted": f["dt_posted"], "url": f["filing_document_url"]})
    return out


def mark_effective(rows: list[dict]) -> list[dict]:
    """``rows`` with ``effective`` true on the newest filing of each registrant and client."""
    newest: dict[tuple, dict] = {}
    for r in sorted(rows, key=lambda r: (datetime.fromisoformat(r["dt_posted"]), r["filing_uuid"])):
        newest[(r["registrant_id"], r["client_id"])] = r
    kept = {r["filing_uuid"] for r in newest.values()}
    return [{**r, "effective": r["filing_uuid"] in kept} for r in rows]


def key_tickers(keys: set[str]) -> dict[str, tuple[str | None, str | None]]:
    """``{client_key: (ticker, ticker_source)}``: the alias (a renamed ticker as its company's of today: PSKY is SKYD
    since 6 Oct 2026, #2784), else the one spine company with that cleaned name (of its
    share classes one on avo's own list first: Comcast is CMCSA, not its note CCZ; with none there, the first by the
    alphabet), else none."""
    from ... import read

    names, ciks = common.spine_names(), common.spine_ciks() or {}
    mine = set(read.my_universe_tickers() or ())
    renamed = {p.symbol: p.ticker for p in ticker_history.periods() if p.valid_to > ALIASES_READ}
    companies: dict[str, dict[str, list[str]]] = {}
    for ticker, name in names.items():
        key = normalise_sponsor(name)
        if key:
            companies.setdefault(key, {}).setdefault(ciks.get(ticker) or ticker, []).append(ticker)
    out: dict[str, tuple[str | None, str | None]] = {}
    for key in keys:
        if key in ALIASES:
            ticker = ALIASES[key] if ALIASES[key] in names else renamed.get(ALIASES[key])
            out[key] = (ticker, BY_ALIAS) if ticker in names else (None, None)
        else:
            hits = list(companies.get(key, {}).values())
            out[key] = (min(hits[0], key=lambda t: (t not in mine, t)), BY_NAME) if len(hits) == 1 else (None, None)
    return out


def client_map(con: duckdb.DuckDBPyConnection, keys_sql: str, notes: list[str], label: str) -> None:
    """``_client_map(client_key, ticker, ticker_source)`` (TEMP) for the distinct keys ``keys_sql`` selects."""
    keys = {r[0] for r in con.execute(f"SELECT DISTINCT client_key FROM ({keys_sql})").fetchall()}
    named = key_tickers(keys) if keys else {}
    lost = sorted(f"{k} ({ALIASES[k]})" for k, (t, _) in named.items() if t is None and ALIASES.get(k))
    if lost:
        notes.append(f"{label}: alias ticker(s) the spine does not hold, left unnamed: {', '.join(lost)}")
    common.temp_rows(con, "_client_map", [("client_key", "TEXT"), ("ticker", "TEXT"), ("ticker_source", "TEXT"),
                                          *common.MAP_DAYS],
                     [{"client_key": k, "ticker": t, "ticker_source": src, "valid_from": common.FIRST,
                       "valid_to": common.LAST} for k, (t, src) in named.items()])


NAMING = common.Naming(("client_key",), client_map, "_client_map")


class Lobbying:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables = (TABLE,)
    feeds: tuple[str, ...] = ()
    cadence = "daily"
    long_read = True                  # a pass stages it under its own fetch lock and builds it afterwards
    starts_by_hand = True             # the first fill is hours of requests: the server thread's, after a backup

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def _quarter(self, ctx: base.RunContext, quarter: str, limit: int | None) -> None:
        """Ask the quarter's pages from its last full stored one on, until the list ends or the run's ``limit``.

        When that page no longer holds the filings it held, the list moved under the stored pages: the quarter is
        read again from page 1, over as many runs as it takes (``reread.json`` says how far it is). Meanwhile no filing
        is missing: the list only moves up, so what left an old page is on the new page before it. A list that gets
        shorter while a run reads it is read again by the next run."""
        held, state = pages(quarter), _reread(quarter)
        page = first = max(1, (state["page"] or (_number(held[-1]) if held else 1)) - 1)
        asked = ctx.pending.setdefault(NAME + ":asked", [0])     # shared by the run's quarters
        params = {"filing_year": quarter[:4], "filing_period": PERIODS[int(quarter[5]) - 1], "ordering": "dt_posted",
                  "page_size": PAGE_SIZE}
        listed, shorter = 0, False
        while True:
            if limit is not None and asked[0] >= limit:
                ctx.pending[NAME + ":more"] = True
                ctx.next_check_due = ctx.as_of.isoformat() if ctx.as_of else None
                return
            asked[0] += 1
            r = base.http_get(ctx, PROVIDER, URL, params={**params, "page": page}, accept=(404,),
                              pacer=base.run_pacer(ctx, PROVIDER))
            past_end = r.status_code == 404                # filings were withdrawn since
            if past_end and page == 1:
                raise base.SourceError(f"{URL} knows no first page of {quarter}")
            answer = {"results": [], "next": None} if past_end else r.json()
            path = page_path(quarter, page)
            stored = base.read_raw_json(path) if path.exists() else {"results": None, "next": None}
            old = stored["results"]
            if old and page == first > 1 and not _ids(old) <= _ids(answer["results"]):
                state["page"], page, first = 1, 1, 0       # 0: checked once a run
                base.write_raw_json(_reread_path(quarter), state)
                continue
            if not past_end:
                if answer["count"] < listed:
                    shorter, state["page"] = True, 1
                    base.write_raw_json(_reread_path(quarter), state)
                listed = answer["count"]
                recount = _meta(path).exists() and base.read_raw_json(_meta(path))["count"] != listed
                base.write_raw_json(_meta(path), {"url": URL, "params": {**params, "page": page},
                                                  "count": answer["count"], "fetched_at": time.time(),
                                                  "run_id": ctx.run_id})
                if old != answer["results"] or bool(stored["next"]) != bool(answer["next"]) or recount:
                    # ``whole`` reads ``next``; a new count alone types the quarter again too, or its issue stays open
                    base.write_raw(path, r.content)
            if not answer["next"]:
                last = page - past_end
                for gone in pages(quarter):                # kept beside the list, no longer a page of it
                    if _number(gone) > last:
                        gone.replace(gone.with_name("past-end-" + gone.name))
                        page_path(quarter, 1).touch()      # the quarter is typed again (``_untyped``)
                if state["page"] and not shorter:
                    base.write_raw_json(_reread_path(quarter), {**state, "page": None})
                return
            page += 1
            if state["page"] and not shorter:
                state["page"] = page
                base.write_raw_json(_reread_path(quarter), state)

    @staticmethod
    def _untyped() -> list[Path]:
        """The first page of every quarter whose Parquet is missing or older than one of its pages: a run that
        stopped half way left its pages on disk, and the next run types them."""
        root = base.raw_root() / "lda" / "lobbying"
        out = []
        for folder in sorted(root.iterdir()) if root.is_dir() else []:
            held = pages(folder.name)
            final = parquet_dir() / f"quarter={folder.name}" / "part-0.parquet"
            if held and (not final.exists() or final.stat().st_mtime < max(p.stat().st_mtime for p in held)):
                out.append(held[0])
        return out

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        for quarter in ended_quarters(as_of):
            self._quarter(ctx, quarter, MAX_PAGES)
        return self._untyped()

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        first = quarter_of(start or end)
        quarters = [q for q in ended_quarters(end, n=4 * (end.year - int(first[:4]) + 1)) if q >= first]
        for quarter in quarters:
            self._quarter(ctx, quarter, None)
        # Every quarter of the range, not only the changed ones: a backfill also carries a new cleaning rule (#1621).
        self.to_parquet_all(ctx, [page_path(q, 1) for q in quarters if pages(q)] + self._untyped())

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for quarter in sorted({raw.parent.name for raw in raws}):
            rows: dict[str, dict] = {}
            seen: set[str] = set()
            metas = []
            for path in pages(quarter):
                answer, meta = json.loads(base.read_raw(path)), base.read_raw_json(_meta(path))
                metas.append(meta)
                seen.update(f["filing_uuid"] for f in answer["results"])
                for r in filing_rows(answer["results"], quarter):      # a filing on two pages is one filing
                    rows[r["filing_uuid"]] = {**r, "fetched_at": meta["fetched_at"], "run_id": meta["run_id"]}
            listed = max(metas, key=lambda m: m["fetched_at"])["count"]
            ctx.notes.append(f"lobbying {quarter}: {len(seen)} of {listed} filings stored, {len(rows)} reports")
            gap, state = listed - len(seen), _reread(quarter)
            whole = not answer["next"] and gap < PAGE_SIZE             # ``answer``: the last page
            if not state["page"] and not ctx.pending.get(NAME + ":more"):          # the quarter was read to its end
                retried_issues.tried(ctx, quarter)
                if gap:
                    retried_issues.issue(ctx, COUNT_ISSUE, quarter, f"{len(seen)} of {listed} filings stored")
                if gap != state["gap"]:                    # a new gap: the next run reads the quarter again
                    base.write_raw_json(_reread_path(quarter), {"page": 1 if gap else None, "gap": gap})
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", SCHEMA, mark_effective([{**r, "whole": whole} for r in rows.values()]))
                out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY client_key, posted, filing_uuid",
                                              parquet_dir() / f"quarter={quarter}" / "part-0.parquet"))
            finally:
                con.close()
        retried_issues.resolve(ctx, NAME, (COUNT_ISSUE,))
        return out

    dirty_keyed = True

    def dirty(self, ctx: base.RunContext):
        return common.keyed_dirty(ctx, self, "quarter")

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return {TABLE: common.build_keyed(ctx, con, NAME, TABLE, SERVED, partitions(parquet_dir(), "quarter"),
                                          "quarter", "quarter, client_key, posted, filing_uuid", NAMING)}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        added, removed = base.compare_with_live(con, KIND, TABLE,
                                                ["filing_uuid", "effective", "whole", "income", "expenses"])
        newest = con.execute(f"SELECT max(posted) FROM {TABLE}").fetchone()[0]
        # A client's own expenses already hold its outside firms' income, so a company counts one of the two.
        n, named, usd, named_usd = con.execute(f"""
            SELECT sum(n), sum(named), sum(usd), sum(usd) FILTER (named > 0)
            FROM (SELECT count(*) AS n, count(ticker) AS named,
                         coalesce(sum(expenses) FILTER (expenses > 0), sum(income)) AS usd
                  FROM {TABLE} WHERE effective GROUP BY quarter, coalesce(ticker, client_key))""").fetchone()
        if n:
            ctx.notes.append(f"lobbying: {named} of {n} reports name a listed company, "
                             f"${(named_usd or 0) / 1e6:.0f}M of ${(usd or 0) / 1e6:.0f}M")
            unnamed = con.execute(f"""
                SELECT client_name FROM {TABLE}
                WHERE effective AND ticker IS NULL AND quarter = (SELECT max(quarter) FROM {TABLE})
                GROUP BY 1 ORDER BY max(coalesce(expenses, income)) DESC NULLS LAST, 1 LIMIT 20""").fetchall()
            ctx.notes.append("lobbying: largest with no ticker: " + "; ".join(r[0] for r in unnamed))
        out = {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
               "source_as_of": (newest or ctx.as_of or self.default_as_of()).isoformat(),
               "rows": common.count(con, TABLE), "added": added, "removed": removed}
        return out


DATASET = Lobbying()
