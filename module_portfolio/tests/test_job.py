"""#1818: a run stores a whole report or nothing, and says only days, counts and states."""
from __future__ import annotations

import io
import logging
import traceback
from datetime import date, datetime, timedelta

import pytest

from revenuechaser.app import dashboard, jobs, runners
from revenuechaser.core import credentials, ledger, rawstore
from revenuechaser.core.providers import ibkr_flex
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.module_portfolio import flex, job, store
from revenuechaser.module_portfolio.tests import flex_xml as xml

pytestmark = pytest.mark.usefixtures("rawstore_tmp_db")

THURSDAY = datetime(2026, 12, 24, 8, 20, tzinfo=job.LOCAL)     # the day after the report's own Wednesday


def _all(table: str) -> list[dict]:
    return rawstore.query(f"SELECT * FROM {table} ORDER BY ALL", db=store.DB)


def _never() -> bytes:
    raise AssertionError("IBKR was asked")


def test_a_report_is_stored_whole_and_the_same_day_again_replaces_it():
    said = job.run(xml.report, now=THURSDAY)
    assert said == "Portfolio: report of 2026-12-23, 6 positions, 1 account(s), 2 days of account value."
    assert len(_all(store.POSITIONS)) == 6 and len(_all(store.CASH)) == 2 and len(_all(store.VALUES)) == 2
    fewer = xml.statement(xml.POSITIONS[:2], values=[xml.value_day("20261223", xml.POSITIONS[:2], 7.0)],
                          cash=(("EUR", 7.0),))
    job.run(lambda: xml.report(fewer), now=THURSDAY)
    assert {r["conid"] for r in _all(store.POSITIONS)} == {"101", "102"} and len(_all(store.CASH)) == 1
    [one] = _all(store.REPORTS)
    assert one["positions"] == 2 and store.newest_day() == date(2026, 12, 23)
    assert [(v["value_date"].day, v["cash"]) for v in _all(store.VALUES)] == [(22, 900.0), (23, 7.0)], \
        "a corrected day lands, a day the report no longer names stays"


def test_the_account_number_is_stored_nowhere():
    job.run(xml.report, now=THURSDAY)
    for table in (store.REPORTS, store.POSITIONS, store.CASH, store.VALUES, store.STATUS):
        rows = _all(table)
        assert rows and xml.ACCOUNT not in repr(rows)
    assert {r["account"] for r in _all(store.REPORTS)} == {"…789"}


def test_a_failed_run_keeps_its_fixed_sentence_for_the_screen():
    job.run(xml.report, now=THURSDAY)
    assert store.last_run()["kind"] == "ok"

    def expired():
        raise ibkr_flex.FlexError(*ibkr_flex.ERRORS["1012"])

    with pytest.raises(job.PortfolioError, match="expired"):
        job.run(expired, now=THURSDAY)
    last = store.last_run()
    assert (last["kind"], last["said"]) == ("key", "The IBKR key has expired. Make a new one.")
    assert len(_all(store.POSITIONS)) == 6, "the report before stays"


def test_a_scheduled_run_asks_only_in_its_hours_and_only_for_a_report_that_is_missing():
    at = THURSDAY.replace
    assert "outside the hours" in job.run(_never, scheduled=True, now=at(hour=6))
    assert "outside the hours" in job.run(_never, scheduled=True, now=at(hour=15))
    assert "6 positions" in job.run(xml.report, scheduled=True, now=at(hour=7))
    assert "already stored" in job.run(_never, scheduled=True, now=at(hour=8))
    assert "6 positions" in job.run(xml.report, now=at(hour=8)), "a run by hand always asks"
    # Friday 25 December is no US session, so on Saturday the last one is Thursday's, which is not stored yet.
    saturday = datetime(2026, 12, 26, 9, tzinfo=job.LOCAL)
    assert job.expected_day(saturday) == date(2026, 12, 24)
    assert "the report of 2026-12-24 is not out yet" in job.run(xml.report, scheduled=True, now=saturday)


def test_a_scheduled_run_that_waited_behind_a_long_job_counts_for_the_hour_it_was_asked_in(monkeypatch):
    seen = []
    monkeypatch.setattr(job, "run", lambda fetch, **kw: seen.append(kw) or "said")
    runners.run_portfolio(scheduled=True, asked_at=THURSDAY.timestamp())
    assert seen == [{"scheduled": True, "now": THURSDAY}]


def test_a_refused_key_is_not_tried_again_that_day_unless_by_hand():
    def expired():
        raise ibkr_flex.FlexError(*ibkr_flex.ERRORS["1012"])

    now = datetime.now(job.LOCAL).replace(hour=9)             # the store stamps the real clock
    with pytest.raises(job.PortfolioError, match="expired"):
        job.run(expired, scheduled=True, now=now)
    assert "expired" in job.run(_never, scheduled=True, now=now)
    assert "6 positions" in job.run(xml.report, scheduled=True, now=now + timedelta(days=1))
    with pytest.raises(job.PortfolioError, match="expired"):
        job.run(expired, now=now)


def test_a_year_of_account_value_is_stored_whole():
    days = [date(2026, 12, 23) - timedelta(days=n) for n in range(250)]
    body = xml.report(xml.statement(values=[xml.value_day(f"{d:%Y%m%d}") for d in days]))
    for _ in range(2):
        job.run(lambda: body, now=THURSDAY)
        assert len(_all(store.VALUES)) == 250


def test_a_report_ibkr_is_still_making_is_an_error_only_in_the_last_hour():
    def busy():
        raise ibkr_flex.FlexError(*ibkr_flex.BUSY)

    assert "asks again" in job.run(busy, scheduled=True, now=THURSDAY)
    for at, scheduled in ((THURSDAY.replace(hour=14), True), (THURSDAY, False)):
        with pytest.raises(job.PortfolioError, match="asks again"):
            job.run(busy, scheduled=scheduled, now=at)


# ── nothing private leaves the run ────────────────────────────────────────────────────────────────────────────

KEY, QUERY = "plantedkey" + "0" * 12, "9988776655"
PRIVATE = (KEY, QUERY, xml.ACCOUNT, "AAAA", "BB B", "BB-B", "4500.0", "5000.0", "INVENTED")


@pytest.fixture
def log():
    """Every logger's output at DEBUG with its tracebacks, as the server log would have it."""
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
    root, was = logging.getLogger(), logging.getLogger().level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    yield out
    root.removeHandler(handler)
    root.setLevel(was)


def _answers(*bodies):
    left = list(bodies)

    def read(url: str) -> bytes:
        assert KEY in url
        body = left.pop(0)
        if isinstance(body, Exception):
            raise body
        return body
    return read


_REFERENCE = b"<FlexStatementResponse><Status>Success</Status><ReferenceCode>42</ReferenceCode></FlexStatementResponse>"


def _refused(code: str) -> bytes:
    return (f"<FlexStatementResponse><Status>Fail</Status><ErrorCode>{code}</ErrorCode>"
            f"<ErrorMessage>{KEY}</ErrorMessage></FlexStatementResponse>").encode()


def _store_error(*_a, **_kw):
    raise rawstore.RawStoreError(f"Constraint Error: duplicate key \"{xml.ACCOUNT}, AAAA, 4500.0\"")


@pytest.mark.parametrize("bodies, status, said", [
    ((_REFERENCE, xml.report()), "done", "6 positions"),
    ((_refused("1012"),), "error", "expired"),
    ((OSError(f"cannot open https://x.invalid/?t={KEY}"),), "error", "did not answer"),
    ((ValueError(f"bad address {KEY}"),), "error", "did not answer"),
    ((_REFERENCE, f"<html>{KEY}".encode()), "error", "no report"),
    ((_REFERENCE, xml.report(xml.statement(({**xml.POSITIONS[0], "position": "AAAA 4500.0"},)))), "error", "no number"),
    ((_REFERENCE, xml.report()), "store", "could not be stored"),
], ids=["good", "refused", "no-line", "bad-address", "no-xml", "bad-field", "store-error"])
def test_no_private_value_reaches_the_log_the_job_or_the_error(monkeypatch, log, bodies, status, said):
    monkeypatch.setenv(credentials.PROVIDERS["ibkr_flex"].env_var, KEY)
    monkeypatch.setenv(ibkr_flex.QUERY_ENV, QUERY)
    monkeypatch.setattr(ibkr_flex, "_read", _answers(*bodies))
    monkeypatch.setattr(ibkr_flex, "PAUSE_S", 0)
    if status == "store":
        monkeypatch.setattr(store, "save", _store_error)
        status = "error"
    record = _run_as_a_job(monkeypatch)
    assert record["status"] == status and said in repr(record)
    last = store.last_run()
    everything = log.getvalue() + repr(record) + last["kind"] + last["said"]
    assert [v for v in PRIVATE if v in everything] == []


def _run_as_a_job(monkeypatch) -> dict:
    """The job as the dashboard runs it, on this thread; its record is what ``/api/job/<id>`` serves."""
    submitted = []
    monkeypatch.setattr(jobs, "submit", lambda module, params: submitted.append((module, params)) or "id")
    answer = panel_test_client(dashboard.app).post("/run/portfolio")
    [(module, params)] = submitted
    assert answer.status_code == 202 and module == "portfolio" and params["scheduled"] is False
    ledger.take_notes()
    try:
        runners.run_portfolio(**params)
        return {"status": "done", "notes": ledger.take_notes()}
    except Exception as exc:  # noqa: BLE001 - what the job runner does with it
        logging.getLogger("jobs").exception("job failed")
        return {"status": "error", "error": str(exc), "trace": traceback.format_exc(),
                "context": repr(exc.__context__)}


def test_without_a_key_the_press_is_refused_and_nothing_is_asked(monkeypatch):
    monkeypatch.delenv(credentials.PROVIDERS["ibkr_flex"].env_var, raising=False)
    answer = panel_test_client(dashboard.app).post("/run/portfolio")
    assert answer.status_code == 400 and answer.get_json()["error"] == "Waiting for the IBKR key."


def test_the_board_has_no_order_and_no_gateway():
    """Read-only by what the code is: the client knows two steps, both GET, and nothing here imports the Gateway."""
    import ast
    import inspect
    from pathlib import Path

    source = inspect.getsource(ibkr_flex)
    steps = {n.args[0].value for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)
             and getattr(n.func, "id", "") == "_ask"}
    assert steps == {"SendRequest", "GetStatement"} and "data=" not in source and "method=" not in source
    package = Path(flex.__file__).parent
    for path in [Path(ibkr_flex.__file__), *package.glob("*.py")]:
        imports = [n for n in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                   if isinstance(n, (ast.Import, ast.ImportFrom))]
        names = {part for n in imports for a in n.names
                 for part in f"{getattr(n, 'module', None) or ''}.{a.name}".split(".")}
        assert not names & {"ibkr_tws", "ibapi", "ib_insync"}, path.name
