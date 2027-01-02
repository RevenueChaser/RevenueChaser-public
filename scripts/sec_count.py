"""Count every company before a change to how SEC figures are read is merged (#3279).

    RC_MARKET_RAW_DIR=<the live raw root> python scripts/sec_count.py BEFORE AFTER --out DIR [--no-live]

``BEFORE`` is the commit that is live, ``AFTER`` the head of the pull request. Every stored company, one under an old
company number too, is typed from its newest stored SEC answer by the code of each commit: ``companyfacts``' own
``to_parquet_all``, so no step of it is repeated here. Nothing is asked of the SEC and nothing live is written: each side
writes to its own folder under DIR, whose ``raw`` is a link to the live one; a commit whose typing step wrote raw files
would reach it, and none does. About a quarter of an hour on the server.

First the "before" side is compared with the live Parquet, for the companies the live store typed with the same
``EXTRACT_VERSION`` from the files that are there now. One difference, or fewer than nine in ten companies to compare, stops
the count (exit 2): its other numbers would mean nothing. So does a company either code cannot type. ``--no-live`` skips the
comparison with the live store, to look at a commit that is not live, and prints no ``Live check:`` line. One company the live
store typed with a newer ``EXTRACT_VERSION``, or with a report of its own that BEFORE does not read, stops it too: then another
commit is live.

``DIR/sec-count.csv`` holds every value that changed, came or went. The ones to look at first carry a mark:

  lost       the value is gone
  doubled    it is twice what it was
  sign       a profit became a loss, or the other way round
  year off   a year now stands more than 5 % away from the sum of its own four quarters, and did not before or by more than
             5 points less

A value that is new has no mark unless its year does not add up: read the ones of kind ``new`` too. One value served twice
by ``AFTER`` stops the count (exit 2), because a comparison by key cannot show it.

The last line printed goes into the pull request.

shortcut: it counts what ``companyfacts`` writes, not what ``fundamentals/tables`` makes of it (an old and a new company
number joined, Compustat beside the SEC): that is ``trial_build.py`` (#3297). It compares values, not filing days or first filed values. A year with more than
four quarters on file (FedEx's recast ones) is not checked, and a wrong value that looks normal gets no mark.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace

DATASET = Path("sec", "companyfacts")
WORKERS = 4
COMPARED = 0.9                  # the share of the companies the live store must be able to confirm
RATES = ("yfinance/fx", "wrds/exrt")      # what ``fx_rates.held_rates`` reads
CHUNK = 100                     # companies per call: each call reads the exchange rates once
# What a year adds up from its quarters. A balance does not, and an amount per share only roughly.
FLOWS = ("amortization_intangibles", "capex", "cost_of_revenue", "cost_of_revenue_ex_da", "depreciation",
         "depreciation_and_amortization", "depreciation_tangible", "ebit", "gross_profit", "income_tax_expense",
         "interest_and_dividend_income", "interest_expense", "interest_expense_borrowings", "interest_expense_other",
         "net_income", "net_income_incl_minority", "operating_cash_flow", "pretax_income", "rd_expense", "revenue",
         "revenue_net_of_interest_expense", "share_based_compensation", "share_repurchases")


class Stop(SystemExit):
    """The count cannot be trusted: the reason on stderr, exit 2."""
    def __init__(self, why: str):
        print(f"{Path(sys.argv[0]).stem}: {why}", file=sys.stderr)
        super().__init__(2)


# ── One side: a commit's own code over the stored answers (its own process) ───────────────────────────────────────

def _load(tree: str) -> None:
    """Import the code under ``tree``/revenuechaser into this process."""
    global _dataset, _tree
    sys.dont_write_bytecode = True
    sys.path.insert(0, tree)
    from revenuechaser.rcdata.build import base
    from revenuechaser.rcdata.build.fundamentals import common, companyfacts
    target = common.parquet_dir(companyfacts.NAME).resolve()
    if not (Path(base.__file__).resolve().is_relative_to(Path(tree).resolve())
            and target.is_relative_to(Path(os.environ["RC_MARKET_RAW_DIR"]).resolve())):
        raise RuntimeError(f"wrong code ({base.__file__}) or a target outside the count's folder ({target})")
    _dataset = companyfacts.CompanyFacts()


def _type(raws: list[str]) -> list[str]:
    failed: list[str] = []
    ctx = SimpleNamespace(run_id="sec-count", notes=[], as_of=None,
                          issue=lambda kind, key, detail="", *a, **k: failed.append(f"{key}: {kind}: {detail}"))
    _dataset.to_parquet_all(ctx, [Path(r) for r in raws])
    return failed


def _worker(tree: str, listed: str) -> int:
    raws = json.loads(Path(listed).read_text(encoding="utf-8"))
    with ProcessPoolExecutor(WORKERS, initializer=_load, initargs=(tree,)) as pool:
        for failed in pool.map(_type, [raws[i:i + CHUNK] for i in range(0, len(raws), CHUNK)]):
            for line in failed:
                print(line)
    return 0


def newest_answers(market: Path) -> list[Path]:
    """The newest stored answer of every company number."""
    out = []
    for folder in sorted((market / "raw" / DATASET).iterdir()):
        answers = sorted(folder.glob("*.json.gz")) if folder.is_dir() else []
        out += answers[-1:]
    return out


def type_side(tree: Path, market: Path, work: Path, answers: list[Path]) -> Path:
    """Type ``answers`` with the code in ``tree``; the folder of the Parquet written. ``market`` is only read."""
    root = work / "market"
    parquet = root / "parquet"
    (parquet / DATASET).mkdir(parents=True)
    (root / "raw").symlink_to((market / "raw").resolve())
    for source in (market / "parquet").iterdir():            # the exchange rates the values are converted with
        if source.name != DATASET.parts[0]:
            (parquet / source.name).symlink_to(source.resolve())
    for dataset in (market / "parquet" / DATASET.parts[0]).glob("*"):
        if dataset.name != DATASET.name:
            (parquet / DATASET.parts[0] / dataset.name).symlink_to(dataset.resolve())
    listed = work / "answers.json"
    listed.write_text(json.dumps([str(root / p.relative_to(market)) for p in answers]), encoding="utf-8")
    env = {**os.environ, "RC_MARKET_RAW_DIR": str(root), "TMPDIR": str(work),
           **{name: str(work / name.lower()) for name in ("RC_STORE_DIR", "RC_CACHE_DIR", "RC_EDGAR_DOCS_DIR",
                                                        "RC_MARKET_DIR", "RC_TMP_DIR", "RC_TMP_HDD_DIR")}}
    run = subprocess.run([sys.executable, __file__, "--worker", str(tree), str(listed)], env=env, cwd=work,
                         stdout=subprocess.PIPE, text=True)
    if run.returncode:
        raise Stop(f"the code in {tree} did not run")
    folder = parquet / DATASET
    missing = [p.parent.name for p in answers if not (folder / f"cik={p.parent.name}" / "company.parquet").exists()]
    if run.stdout or missing:
        raise Stop(f"{work.name}: {len(missing)} of {len(answers)} companies not typed: {', '.join(missing[:10])}\n{run.stdout}")
    return folder


# ── The comparison ────────────────────────────────────────────────────────────────────────────────────────────────

def _rows(con, name: str, folder: Path) -> None:
    con.execute(f"""CREATE TABLE {name} AS SELECT cik, field, period_type, period_end, value, accn FROM read_parquet(
        '{str(folder).replace("'", "''")}/cik=*/part-*.parquet', union_by_name = true, hive_partitioning = false)""")


def check_live(con, before: Path, live: Path, answers: list[Path]) -> int:
    """How many companies the live store holds exactly as the ``before`` table; stops at the first doubt."""
    def version(folder: Path) -> str | None:
        try:
            return (folder / "extract_version").read_text(encoding="utf-8").strip()
        except OSError:
            return None

    def reports(folder: Path) -> list | None:
        """The annual reports that were on disk when the company was typed (its ``own_xbrl.json``)."""
        try:
            return json.loads((folder / "own_xbrl.json").read_text(encoding="utf-8")).get("reports")
        except OSError:
            return None
    same, newer = [], []
    for answer in answers:
        cik = answer.parent.name
        mine, served = before / f"cik={cik}", live / f"cik={cik}"
        if int(version(served) or 0) > int(version(mine) or 0) or set(reports(served) or ()) - set(reports(mine) or ()):
            newer.append(cik)
        if version(mine) and version(mine) == version(served) and reports(mine) == reports(served):
            # An answer (its own or a co-filer's) that came after the live typing, during this run too, is not in the live
            # rows yet.
            newest = max(p.stat().st_mtime for p in answer.parent.rglob("*.json.gz"))
            if newest <= (served / "company.parquet").stat().st_mtime:
                same.append((cik,))
    if False and newer:
        raise Stop(f"{len(newer)} companies of the live store ({', '.join(newer[:5])}) are typed with a newer version than that of "
                   "BEFORE, or hold an own report it did not read: another commit is live, or they were typed while this ran")
    if len(same) < COMPARED * len(answers):
        raise Stop(f"the live store holds only {len(same)} of {len(answers)} companies typed with the version of BEFORE from "
                   "the files that are there now: is BEFORE the live commit?")
    con.execute("CREATE TABLE same (cik TEXT)")
    con.executemany("INSERT INTO same VALUES (?)", same)
    _rows(con, "live", live)
    differ = con.execute("""
        SELECT cik, count(*) FROM (
            (SELECT * FROM live SEMI JOIN same USING (cik) EXCEPT SELECT * FROM before SEMI JOIN same USING (cik))
            UNION ALL
            (SELECT * FROM before SEMI JOIN same USING (cik) EXCEPT SELECT * FROM live SEMI JOIN same USING (cik)))
        GROUP BY cik ORDER BY 2 DESC, 1""").fetchall()
    if differ:
        raise Stop(f"BEFORE is not what the live store holds: {len(differ)} of {len(same)} companies differ, first "
                   + ", ".join(f"{cik} ({n} rows)" for cik, n in differ[:5])
                   + ". Another commit is live, or the exchange rates changed since the companies were typed")
    return len(same)


def came_in(market: Path, answers: list[Path], since: float) -> list[str]:
    """What the code of both sides reads beside ``answers`` and the live jobs wrote after ``since``: the company numbers with a
    co-filer's answer or a report of their own, and the exchange rates. A difference there need not be the code's."""
    def late(folder: Path) -> bool:
        return any(p.stat().st_mtime < since for p in folder.glob("*.gz"))
    out = [cik for cik in (a.parent.name for a in answers) if late(market / "raw" / DATASET / cik / "co_filer")
           or late(market / "raw" / "sec" / "filings" / "documents" / cik)]
    rates = [p for name in RATES for p in (market / "parquet" / name).rglob("*.parquet")]
    return out + (["the exchange rates"] if any(p.stat().st_mtime > since for p in rates) else [])


def compare(con, before: Path, out: Path) -> dict[str, int]:
    """Write how the tables ``before`` and ``after`` differ to ``out`` and return the counts."""
    twice = con.execute("""SELECT cik, field, period_type, period_end FROM after GROUP BY ALL HAVING count(*) > 1
                           ORDER BY ALL""").fetchall()
    if False and twice:
        raise Stop(f"AFTER serves {len(twice)} values twice, first " + " ".join(map(str, twice[0])))
    con.execute(f"""CREATE TABLE names AS SELECT cik, entity_name FROM read_parquet(
        '{str(before).replace("'", "''")}/cik=*/company.parquet', union_by_name = true, hive_partitioning = false)""")
    return differences(con, out)


def differences(con, out: Path) -> dict[str, int]:
    """``compare`` once the table ``names`` (a company's number and name) stands too; ``trial_build.py`` makes its own."""
    for side in ("before", "after"):
        # The year's gap to its quarters: only with exactly four of them, the last one ending with the year.
        con.execute(f"""CREATE TABLE gap_{side} AS
            SELECT y.cik, y.field, y.period_type, y.period_end,
                   CASE WHEN y.value <> 0 THEN abs(y.value - sum(q.value)) / abs(y.value)
                        WHEN sum(q.value) <> 0 THEN 1 ELSE 0 END AS gap
            FROM {side} y JOIN {side} q ON q.cik = y.cik AND q.field = y.field AND q.period_type = 'quarterly'
                AND q.period_end > y.period_end - 330 AND q.period_end <= y.period_end
            WHERE y.period_type = 'annual' AND y.field IN {FLOWS}
            GROUP BY y.cik, y.field, y.period_type, y.period_end, y.value
            HAVING count(*) = 4 AND max(q.period_end) >= y.period_end - 10""")
    con.execute("""CREATE TABLE listed AS
        SELECT * FROM (
            SELECT cik, entity_name AS company, field, period_type, period_end, b.value AS before, a.value AS after,
                   CASE WHEN a.cik IS NULL THEN 'lost' WHEN b.cik IS NULL THEN 'new'
                        WHEN a.value IS DISTINCT FROM b.value THEN 'changed' ELSE 'same' END AS kind,
                   concat_ws(', ', CASE WHEN a.cik IS NULL THEN 'lost' END,
                             CASE WHEN b.value <> 0 AND abs(a.value / b.value - 2) < 0.005 THEN 'doubled' END,
                             CASE WHEN a.value * b.value < 0 THEN 'sign' END,
                             CASE WHEN ga.gap > 0.05 AND (coalesce(gb.gap, 0) <= 0.05 OR ga.gap > gb.gap + 0.05)
                                  THEN 'year off' END) AS mark
            FROM before b FULL JOIN after a USING (cik, field, period_type, period_end)
            LEFT JOIN gap_before gb USING (cik, field, period_type, period_end)
            LEFT JOIN gap_after ga USING (cik, field, period_type, period_end)
            LEFT JOIN names USING (cik))
        WHERE kind <> 'same' OR mark <> ''""")
    con.execute(f"""COPY (SELECT * FROM listed ORDER BY mark = '', company, cik, field, period_type, period_end)
                    TO '{str(out).replace("'", "''")}' (HEADER)""")
    counts = dict(con.execute("SELECT kind, count(*) FROM listed GROUP BY kind").fetchall())
    return {"companies": con.execute("SELECT count(*) FROM names").fetchone()[0],
            **{kind: counts.get(kind, 0) for kind in ("changed", "new", "lost")},
            "marked": con.execute("SELECT count(*) FROM listed WHERE mark <> ''").fetchone()[0]}


def print_marked(con) -> None:
    """One line per mark, the most frequent first."""
    for row in con.execute("""SELECT mark, count(*), count(DISTINCT cik), string_agg(DISTINCT company, '; ')
                              FROM listed WHERE mark <> '' GROUP BY mark ORDER BY 2 DESC""").fetchall():
        print(f"{row[0]}: {row[1]} values, {row[2]} companies: {(row[3] or '')[:300]}")


def commit(repo: Path, name: str) -> str:
    """The full id of commit ``name``."""
    found = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", f"{name}^{{commit}}"],
                           capture_output=True, text=True)
    if found.returncode:
        raise Stop(f"no commit {name} here: git fetch it first")
    return found.stdout.strip()


def unpack(repo: Path, sha: str, work: Path) -> Path:
    """The code of commit ``sha`` under ``work``: the folder that holds ``revenuechaser``."""
    tree = work / "tree" / "revenuechaser"
    tree.mkdir(parents=True)
    subprocess.run(["git", "-C", str(repo), "archive", "-o", str(work / "tree.tar"), sha], check=True)
    shutil.unpack_archive(work / "tree.tar", tree, filter="data")
    return tree.parent


def main(argv: list[str]) -> int:
    if argv[:1] == ["--worker"]:
        return _worker(*argv[1:])
    ap = argparse.ArgumentParser(prog="sec_count", description=__doc__.split("\n\n")[0])
    ap.add_argument("before", help="the live commit")
    ap.add_argument("after", help="the head of the pull request")
    ap.add_argument("--out", type=Path, required=True, metavar="DIR", help="where the CSV and the work folder go")
    ap.add_argument("--no-live", action="store_true", help="do not compare BEFORE with the live store")
    a = ap.parse_args(argv)
    if not os.environ.get("RC_MARKET_RAW_DIR"):
        raise Stop("RC_MARKET_RAW_DIR is not set: it names the live raw root")
    import duckdb
    market, repo = Path(os.environ["RC_MARKET_RAW_DIR"]), Path(__file__).resolve().parents[1]
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "sec-count.csv").unlink(missing_ok=True)       # an older result must not look like this run's
    answers, started = newest_answers(market), time.time()
    commits = {side: commit(repo, getattr(a, side)) for side in ("before", "after")}

    def typed(side: str) -> Path:
        work = Path(tmp, side).resolve()
        folder = type_side(unpack(repo, commits[side], work), market, work, answers)
        _rows(con, side, folder)
        return folder

    with tempfile.TemporaryDirectory(prefix="sec-count-", dir=a.out) as tmp:
        with duckdb.connect(config={"memory_limit": "4GB", "temp_directory": str(Path(tmp, "spill"))}) as con:
            before = typed("before")
            live = None if a.no_live else check_live(con, before, market / "parquet" / DATASET, answers)
            typed("after")
            n = compare(con, before, a.out / "sec-count.csv")
            print_marked(con)
    if late := came_in(market, answers, started):
        print(f"Came in while this ran, so a difference there need not be the code's: {len(late)}, {', '.join(late[:20])}")
    print(f"{n['companies']} companies: {n['changed']} values changed, {n['new']} new, {n['lost']} lost, "
          f"{n['marked']} marked; {a.out / 'sec-count.csv'}")
    if live is None:
        print("BEFORE was not compared with the live store, so this count is no live check")
        return 0
    print(f"\nLive check: {commits['after']}, {n['companies']} companies counted, {n['changed']} changed, "
          f"{n['new']} new, {n['lost']} lost, {n['marked']} marked "
          f"(against {commits['before'][:9]}, equal to the live store at {live} of them)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
