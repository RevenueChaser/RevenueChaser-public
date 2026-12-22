"""``source_difference``: where Compustat's value, or a feed's reported EPS, is not the SEC's, and why (#2207).

One row per difference, with the first reason that the stored numbers prove; a reason is a second number that matches,
never a guess, so a row with no reason is a mismatch nobody has explained yet. The comparison is the build's own
(``wrds_fund.agreement``: period ends within ``PERIOD_DAYS``, money ``MONEY_TOLERANCE``, EPS ``EPS_TOLERANCE``,
``funda`` against the first-reported value, IFRS filers left out of all and financials out of revenue).

Measured 22 Dec 2026 on the live store's backup: about 208,000 differences, 142,000 with a reason. Most are not errors:
a feed's EPS is the company's adjusted one (67,000, a second feed gives the same number) and Compustat's debt holds the
lease liabilities (44,000, to the thousandth). Over half of the unexplained rows are debt.
"""
from __future__ import annotations

import duckdb

from . import av_earnings, facts, filings, fx_rates, uw_frozen, wrds_fund, yf_earnings

#: Reason -> what proves it, in the order they are tried.
REASONS = {
    "currency": "the ratio of the two is the rate of a currency its annual report's segments are in",
    "restatement": "the value is the SEC's other version of the period: the first reported, or the newest",
    "fiscal_shift": "money: the value is, to the thousandth, the SEC's of the period before or after",
    "leases": "debt: the value is a debt line of the filing with its lease liabilities, or another of its debt lines",
    "split": "EPS: one ratio repeats over the company's periods (and against Compustat the net income agrees)",
    "per_share": "EPS: the net income agrees, so the gap is the share count or what is taken off before it",
    "net_income": "EPS: the net income's ratio closes three quarters of the gap or all but a cent; it has its own row",
    "adjusted_eps": "a feed's EPS that a second feed gives as well: the company's adjusted figure, not GAAP",
}
SCHEMA = [("cik", "TEXT NOT NULL"), ("source", "TEXT NOT NULL"), ("field", "TEXT NOT NULL"),
          ("period_type", "TEXT NOT NULL"), ("period_end", "DATE NOT NULL"), ("value", "DOUBLE NOT NULL"),
          ("sec_value", "DOUBLE NOT NULL"), ("reason", "TEXT")]
CHECK = f"CHECK (reason IN {tuple(REASONS)})"

#: How far a ratio may stand from a rate (Compustat converts at its own rate) or from its repeat (EPS are in cents).
RATIO_TOLERANCE = 0.05
#: A neighbouring period or a sum of debt lines must match closer than ``MONEY_TOLERANCE``: debt moves less than that
#: between two quarters, and several sums are tried. An EPS is a small round number that meets its neighbour by chance:
#: there a shift shows on the net income's own row.
EXACT = 0.001
#: A ratio closer to 1 than this is not a split.
SPLIT_RATIO = 1.4
#: A currency this near the dollar (EUR, CHF, GBP at times) proves nothing: its rate looks like any small gap. Such a
#: filer's converted values stay without a reason, and a rate that crosses this line changes the label by period.
NEAR_PARITY = 1.25
FEED_SPLIT_PERIODS = 3
DEBT_LINES = ("total_debt", "debt_and_lease_total", "lt_debt_total", "debt_combined_total")
_LEASES = {"op": "operating_lease", "fin": "finance_lease"}
_FIELDS = ("revenue", "net_income", "eps_diluted", "total_debt")


def _same(a: str, b: str, field: str = "field") -> str:
    """SQL: ``a`` is ``b``, by the tolerance of ``field`` (a column, or a quoted name)."""
    return (f"coalesce(CASE WHEN {field} = 'eps_diluted' "
            f"THEN {wrds_fund.eps_gap(a, b)} <= {wrds_fund.EPS_TOLERANCE} ELSE "
            f"abs({a} - ({b})) <= {wrds_fund.MONEY_TOLERANCE} * greatest(abs({a}), abs({b})) END, false)")


def _compustat() -> str:
    """Every value of ``fundq`` and ``funda`` that has a field here, in USD units."""
    parts = []
    for ds, q, ptype in ((wrds_fund.FUNDQ, "q", facts.QUARTERLY), (wrds_fund.FUNDA, "", facts.ANNUAL)):
        money = wrds_fund.MILLION
        items = {"revenue": f"revt{q} * {money}", "net_income": f"ni{q} * {money}", "eps_diluted": f"epsfx{q}",
                 "total_debt": f"(dltt{q} + dlc{q}) * {money}"}
        parts += [f"""SELECT c.cik, w.gvkey, '{ds.name}' AS source, '{field}' AS field, '{ptype}' AS period_type,
                             w.datadate AS day, {item} AS value
                      FROM {ds.staging} w JOIN {wrds_fund._links()} c ON c.gvkey = w.gvkey
                      WHERE c.cik NOT IN ({wrds_fund.left_out(field != "revenue")})""" for field, item in items.items()]
    return " UNION ALL ".join(parts)


def _lease(prefix: str) -> str:
    noncurrent, current, total = (f"max(value) FILTER (WHERE field = '{prefix}_{part}')"
                                  for part in ("noncurrent", "current", "total"))
    return f"coalesce({noncurrent} + {current}, {total}, {noncurrent}, 0)"


def load(con: duckdb.DuckDBPyConnection) -> None:
    """Fill the empty served table ``source_difference`` from the tables and staging of this build."""
    days = wrds_fund.PERIOD_DAYS
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _sec AS
        SELECT cik, field, period_type, period_end, value, coalesce(first_value, value) AS first,
               lag(value) OVER p AS before, lead(value) OVER p AS after
        FROM fundamental_fact WHERE NOT preliminary AND period_type IN ('{facts.QUARTERLY}', '{facts.ANNUAL}')
                                AND field IN {_FIELDS}
        WINDOW p AS (PARTITION BY cik, field, period_type ORDER BY period_end)""")
    feeds = (f"SELECT cik, NULL AS gvkey, source, 'eps_diluted' AS field, '{facts.QUARTERLY}' AS period_type, "
             f"period_end AS day, eps_reported AS value FROM earnings_reported "
             f"WHERE cik NOT IN ({wrds_fund.left_out()})")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _pair AS
        SELECT o.cik, o.source, o.field, o.period_type, s.period_end, o.value,
               CASE WHEN o.source = '{wrds_fund.FUNDA.name}' THEN s.first ELSE s.value END AS sec_value,
               s.value AS newest, s.first, s.before, s.after
        FROM ({_compustat()} UNION ALL {feeds}) o
        JOIN _sec s ON s.cik = o.cik AND s.field = o.field AND s.period_type = o.period_type
                   AND abs(date_diff('day', s.period_end, o.day)) <= {days}
        WHERE o.value IS NOT NULL
        QUALIFY row_number() OVER (PARTITION BY o.cik, o.source, o.field, o.period_type, s.period_end
                                   ORDER BY abs(date_diff('day', s.period_end, o.day)), o.day, o.gvkey) = 1""")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _diff AS
        SELECT *, value / nullif(sec_value, 0) AS ratio FROM _pair WHERE NOT {_same('value', 'sec_value')}""")
    # A converted currency is in no company row (``non_usd_units`` names only those no rate reaches): its report's
    # segment rows keep it.
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _currency AS
        SELECT DISTINCT cik, unit AS currency FROM segment_revenue
        WHERE source = '{filings.NAME}' AND unit <> '{fx_rates.USD}'""")
    con.execute("CREATE OR REPLACE TEMP TABLE _rate (currency TEXT, day DATE, rate DOUBLE)")
    held = fx_rates.held_rates() if con.execute("SELECT count(*) FROM _currency").fetchone()[0] else {}
    for (currency,) in con.execute("SELECT DISTINCT currency FROM _currency ORDER BY 1").fetchall():
        if currency in held:
            con.execute("INSERT INTO _rate SELECT ?, unnest(?)::DATE, unnest(?)",
                        [currency, held[currency][0], held[currency][1]])
    # The rate of the period's end.
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _converted AS
        SELECT DISTINCT d.cik, d.source, d.field, d.period_type, d.period_end
        FROM _diff d JOIN _currency c ON c.cik = d.cik
        ASOF JOIN _rate r ON r.currency = c.currency AND r.day <= d.period_end
        WHERE d.ratio > 0 AND greatest(r.rate, 1 / r.rate) >= {NEAR_PARITY}
              AND least(abs(d.ratio * r.rate - 1), abs(d.ratio / r.rate - 1)) <= {RATIO_TOLERANCE}""")
    lines = ", ".join(f"max(value) FILTER (WHERE field = '{f}') AS {f}" for f in DEBT_LINES)
    leases = ", ".join(f"{_lease(prefix)} AS {name}" for name, prefix in _LEASES.items())
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _debt AS
        SELECT cik, period_type, period_end, {lines}, {leases} FROM fundamental_fact WHERE NOT preliminary
        GROUP BY cik, period_type, period_end""")
    debt = " OR ".join(f"coalesce(abs(d.value - (b.{line} + {extra})) <= {EXACT} * abs(d.value), false)"
                       for line in DEBT_LINES for extra in ("0", "b.op", "b.fin", "b.op + b.fin"))
    repeats = (f"(SELECT count(*) FROM _diff o WHERE o.cik = d.cik AND o.source = d.source AND o.field = d.field "
               f"AND abs(o.ratio / d.ratio - 1) <= {RATIO_TOLERANCE})")
    split = f"d.field = 'eps_diluted' AND d.ratio > 0 AND greatest(d.ratio, 1 / d.ratio) >= {SPLIT_RATIO}"
    # A feed has no net income beside it, so its ratio must be a whole factor and stand in more periods.
    whole = "greatest(d.ratio, 1 / d.ratio)"
    whole = f"abs({whole} / round({whole}) - 1) <= 0.02 AND round({whole}) >= 2"
    con.execute(f"""
        INSERT INTO source_difference
        SELECT d.cik, d.source, d.field, d.period_type, d.period_end, d.value, d.sec_value, CASE
            WHEN v.cik IS NOT NULL THEN 'currency'
            WHEN {_same('d.value', 'd.newest', 'd.field')} OR {_same('d.value', 'd.first', 'd.field')}
                THEN 'restatement'
            WHEN d.field <> 'eps_diluted' AND d.value <> 0 AND least(abs(d.value - d.before), abs(d.value - d.after))
                                              <= {EXACT} * abs(d.value) THEN 'fiscal_shift'
            WHEN d.field = 'total_debt' AND d.value <> 0 AND ({debt}) THEN 'leases'
            WHEN {split} AND n.cik IS NOT NULL AND x.cik IS NULL AND {repeats} >= 2 THEN 'split'
            WHEN {split} AND n.cik IS NULL AND {whole} AND {repeats} >= {FEED_SPLIT_PERIODS} THEN 'split'
            WHEN d.field = 'eps_diluted' AND n.cik IS NOT NULL AND x.cik IS NULL THEN 'per_share'
            WHEN d.field = 'eps_diluted' AND abs(d.value - d.sec_value * x.ratio)
                                             <= greatest({wrds_fund.EPS_TOLERANCE}, abs(d.value - d.sec_value) / 4)
                THEN 'net_income'
            WHEN d.source NOT IN ('{wrds_fund.FUNDQ.name}', '{wrds_fund.FUNDA.name}') AND EXISTS (
                SELECT 1 FROM (SELECT cik, period_end, eps_reported, '{av_earnings.NAME}' AS source
                               FROM {av_earnings.STAGING}
                               UNION ALL SELECT cik, period_end, eps_reported, '{uw_frozen.NAME}'
                               FROM {uw_frozen.STAGING}
                               UNION ALL SELECT r.cik, r.period_end, y.eps_reported, '{yf_earnings.NAME}'
                               FROM {yf_earnings.STAGING} y JOIN earnings_reported r ON r.cik = y.cik
                                AND abs(date_diff('day', r.report_date, y.report_date)) <= {yf_earnings.MATCH_DAYS}) f
                WHERE f.cik = d.cik AND f.source <> d.source
                  AND abs(date_diff('day', f.period_end, d.period_end)) <= {days}
                  AND {wrds_fund.eps_gap('f.eps_reported', 'd.value')} <= {wrds_fund.EPS_TOLERANCE}) THEN 'adjusted_eps'
            END
        FROM _diff d
        LEFT JOIN _converted v ON v.cik = d.cik AND v.source = d.source AND v.field = d.field
                              AND v.period_type = d.period_type AND v.period_end = d.period_end
        LEFT JOIN _debt b ON b.cik = d.cik AND b.period_type = d.period_type AND b.period_end = d.period_end
        LEFT JOIN _pair n ON n.cik = d.cik AND n.source = d.source AND n.field = 'net_income'
                         AND n.period_type = d.period_type AND n.period_end = d.period_end
        LEFT JOIN _diff x ON x.cik = d.cik AND x.source = d.source AND x.field = 'net_income'
                         AND x.period_type = d.period_type AND x.period_end = d.period_end""")
    for name in ("_sec", "_pair", "_diff", "_currency", "_rate", "_converted", "_debt"):
        con.execute(f"DROP TABLE {name}")


def note(con: duckdb.DuckDBPyConnection) -> str:
    """The differences of this build in one line: how many, by reason, and how many nothing explains."""
    rows = con.execute("SELECT reason, count(*) FROM source_difference GROUP BY 1 ORDER BY 2 DESC, 1").fetchall()
    unexplained = sum(n for reason, n in rows if reason is None)
    named = ", ".join(f"{reason} {n}" for reason, n in rows if reason is not None)
    return f"{sum(n for _, n in rows)} differences from the SEC: {named or 'none explained'}; {unexplained} unexplained"
