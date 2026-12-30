"""#2346: the Credit Report's reading is written by the EVREN job credit_report.reading, then checked on ingest.

No network: a fake client returns canned JSON replies and records every call. The PDFs are invented bytes and the
page text is Turkish-like with invented values; no real report is here.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from revenuechaser.core import llm_jobs, rawstore
from revenuechaser.module_credit_report import ingest, reader

PAGES = [
    "Kapak\nRapor X1\nRapor tarihi 3 Ocak 2026\n",
    "1  Kredi Risk Primleri\n   Seri                         2 Oca kesiti    Değişim\n"
    "   Yüksek getirili risk primi   301 bp          +11 bp\n",
]
CELL = {"section": "credit_spreads", "item": "Yüksek getirili risk primi", "column": "2 Oca kesiti",
        "printed": "301", "unit": "bp", "asof_date": "2026-01-02", "page": 2,
        "snippet": "Yüksek getirili risk primi 301 bp"}


@pytest.fixture(autouse=True)
def _no_settle(monkeypatch):
    monkeypatch.setattr(ingest, "SETTLE_SECONDS", 0)


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, system, user, **kw):
        self.calls.append({"system": system, "user": user, **kw})
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


def _use(monkeypatch, replies, provider="evren", model="evren-x"):
    fake = FakeClient(replies)
    monkeypatch.setattr(llm_jobs, "pair", lambda job: (provider, model))
    monkeypatch.setattr(llm_jobs, "client", lambda job: fake)
    return fake


def _map_reply(**kw):
    data = {"layout": "numbered", "report_date": "2026-01-03", "date_page": 1,
            "date_printed": "3 Ocak 2026", "run": "X1",
            "sections": {"credit_spreads": [2, 2], "treasury_curve": None, "week_diff": None}}
    data.update(kw)
    return json.dumps(data)


def _sections_reply(*cells):
    return json.dumps({"cells": list(cells)})


def _pages(_pdf):
    return PAGES


def _drop(folder, name="R1.pdf", data=b"%PDF-1.4 invented report one"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    return ingest._sha256(folder / name)


def _reports():
    return {r["sha256"]: r for r in rawstore.query(f"SELECT * FROM {ingest.REPORTS}", db=ingest.DB)}


def _fields(sha):
    return rawstore.query(f"SELECT * FROM {ingest.FIELDS} WHERE sha256 = ? ORDER BY seq", [sha], db=ingest.DB)


def test_a_waiting_report_gets_a_reading_the_firewall_accepts(rawstore_tmp_db, monkeypatch):
    folder = ingest.inbox()
    sha = _drop(folder)
    _use(monkeypatch, [_map_reply(), _sections_reply(CELL)])
    out = reader.run(read_pages=_pages)
    assert out["written"] == 1 and out["failed"] == 0 and out["waiting_left"] == 0
    reading = folder / f"{sha}.extract.json"
    assert reading in out["written_files"] and reading.is_file()
    got = json.loads(reading.read_text(encoding="utf-8"))
    assert got["schema"] == 1 and len(got["cells"]) == 1
    assert ingest.ingest(read_pages=_pages)["ok"] == 1
    assert _reports()[sha]["status"] == ingest.OK
    assert [(f["status"], f["value"]) for f in _fields(sha)] == [("ok", 301.0)]


def test_the_prompt_numbers_every_page(tmp_path, monkeypatch):
    _drop(tmp_path)
    fake = _use(monkeypatch, [_map_reply(), _sections_reply(CELL)])
    reader.run(folder=tmp_path, read_pages=_pages)
    user = fake.calls[0]["user"]
    assert "=== page 1 ===" in user and "=== page 2 ===" in user


def test_a_failed_call_writes_no_reading_and_the_report_still_waits(tmp_path, monkeypatch):
    sha = _drop(tmp_path)
    _use(monkeypatch, [llm_jobs.Error("boom")])
    out = reader.run(folder=tmp_path, read_pages=_pages)
    assert out["failed"] == 1 and out["written"] == 0 and out["waiting_left"] == 1
    assert out["error"] == "boom"
    assert not (tmp_path / f"{sha}.extract.json").exists()


def test_an_auth_error_stops_the_pass(tmp_path, monkeypatch):
    _drop(tmp_path, "R1.pdf", b"%PDF-1.4 invented report one")
    _drop(tmp_path, "R2.pdf", b"%PDF-1.4 invented report two")
    fake = _use(monkeypatch, [llm_jobs.AuthError("denied")])
    out = reader.run(folder=tmp_path, read_pages=_pages)
    assert out["stopped"] == "denied" and out["written"] == 0 and out["failed"] == 0
    assert len(fake.calls) == 1
    assert not list(tmp_path.glob("*.extract.json"))


def test_a_reply_that_is_not_json_writes_nothing(tmp_path, monkeypatch):
    sha = _drop(tmp_path)
    _use(monkeypatch, ["not json"])
    out = reader.run(folder=tmp_path, read_pages=_pages)
    assert out["failed"] == 1 and out["written"] == 0 and out["waiting_left"] == 1
    assert not (tmp_path / f"{sha}.extract.json").exists()


def test_another_layout_is_written_as_such_and_listed_unread(rawstore_tmp_db, monkeypatch):
    folder = ingest.inbox()
    sha = _drop(folder)
    _use(monkeypatch, [_map_reply(layout="other", sections={})])
    out = reader.run(read_pages=_pages)
    assert out["written"] == 1
    got = json.loads((folder / f"{sha}.extract.json").read_text(encoding="utf-8"))
    assert got["report"] == {"layout": "other"} and got["cells"] == []
    assert ingest.ingest(read_pages=_pages)[ingest.OTHER_LAYOUT] == 1
    assert _reports()[sha]["status"] == ingest.OTHER_LAYOUT


def test_the_map_cannot_claim_the_layout_of_a_hand_reading(rawstore_tmp_db, monkeypatch):
    sha = _drop(ingest.inbox())
    _use(monkeypatch, [_map_reply(layout="tables", sections={})])
    reader.run(read_pages=_pages)
    got = json.loads((ingest.inbox() / f"{sha}.extract.json").read_text(encoding="utf-8"))
    assert got["report"] == {"layout": "other (tables)"}
    assert ingest.ingest(read_pages=_pages)[ingest.OTHER_LAYOUT] == 1


def test_a_number_cell_whose_label_is_not_in_its_snippet_is_left_out(tmp_path, monkeypatch):
    _drop(tmp_path)
    bad = dict(CELL, item="Başka bir satır")
    _use(monkeypatch, [_map_reply(), _sections_reply(CELL, bad)])
    out = reader.run(folder=tmp_path, read_pages=_pages)
    assert out["written"] == 1 and out["dropped"] == 1
    paths = list(tmp_path.glob("*.extract.json"))
    got = json.loads(paths[0].read_text(encoding="utf-8"))
    assert [c["item"] for c in got["cells"]] == [CELL["item"]]
    assert got["reader"]["dropped"] == 1


def test_at_most_max_reports_a_pass(tmp_path, monkeypatch):
    for i, name in enumerate(("R1.pdf", "R2.pdf", "R3.pdf"), 1):
        _drop(tmp_path, name, f"%PDF-1.4 invented report {i}".encode())
    _use(monkeypatch, [_map_reply(), _sections_reply(CELL)] * 2)
    out = reader.run(folder=tmp_path, read_pages=_pages, max_reports=2)
    assert out["written"] == 2 and out["waiting_left"] == 1
    assert len(out["written_files"]) == 2


def test_an_existing_reading_is_never_overwritten(tmp_path, monkeypatch):
    sha = _drop(tmp_path)
    reading = tmp_path / f"{sha}.extract.json"
    reading.write_text('{"keep": true}', encoding="utf-8")
    fake = _use(monkeypatch, [])
    out = reader.run(folder=tmp_path, read_pages=_pages)
    assert out["written"] == 0 and out["waiting_left"] == 0
    assert fake.calls == []
    assert reading.read_text(encoding="utf-8") == '{"keep": true}'


def test_a_paid_writer_is_refused(tmp_path, monkeypatch):
    sha = _drop(tmp_path)
    fake = _use(monkeypatch, [], provider="deepseek", model="x")
    out = reader.run(folder=tmp_path, read_pages=_pages)
    assert out["stopped"] == "credit_report.reading runs on EVREN only"
    assert out["written"] == 0 and fake.calls == []
    assert not (tmp_path / f"{sha}.extract.json").exists()


def test_the_reader_names_no_provider():
    source = Path(__file__).resolve().parents[1] / "reader.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                names.append(node.module)
            names.extend(a.name for a in node.names)
    bad = [n for n in names if "providers" in n.split(".")
           or n.split(".")[0] in ("httpx", "requests")]
    assert bad == []


def test_the_fetch_reads_and_checks_in_one_pass(monkeypatch):
    from revenuechaser.app import runners
    written = Path("/tmp/invented-reading.extract.json")
    monkeypatch.setattr(reader, "run", lambda: {
        "written": 1, "failed": 0, "waiting_left": 1, "stopped": None, "error": None,
        "provider": "evren", "model": "evren-x", "calls": 2, "dropped": 0,
        "written_files": [written]})
    calls = []

    def fake_ingest(*, fresh=frozenset()):
        calls.append(set(fresh))
        return {"waiting": 0, "ok": 1, "issues": 0, "unreadable": 0, "other_layout": 0,
                "unchanged": 0, "settling": 0}

    monkeypatch.setattr(ingest, "ingest", fake_ingest)
    notes = []
    monkeypatch.setattr(runners.ledger, "add_note", notes.append)
    runners.run_credit_report()
    assert calls == [{written}]
    assert "Credit report reading: 1 written by evren evren-x" in notes[0]


@pytest.mark.parametrize("replies", [
    ["{}"],                                                                     # no layout
    [_map_reply(sections={"credit_spreads": [0, 2], "treasury_curve": ["2", "2"]})],   # no usable page range
    [_map_reply(), json.dumps({"cells": None})],                                # a section with no cells list
    [_map_reply(), _sections_reply(dict(CELL, item="Başka bir satır"))],        # every cell dropped: no cell left
    [_map_reply(report_date=None)],                                             # a date the firewall refuses
    [_map_reply(), _sections_reply(dict(CELL, printed="999", snippet="Yüksek getirili risk primi 999 bp"))],
])
def test_a_reply_that_reads_nothing_writes_no_reading_and_the_report_waits(tmp_path, monkeypatch, replies):
    # review of PR #2478: an empty or broken reply must not become a reading that is never read again
    sha = _drop(tmp_path)
    _use(monkeypatch, replies)
    out = reader.run(folder=tmp_path, read_pages=_pages)
    assert out["failed"] == 1 and out["written"] == 0 and out["waiting_left"] == 1
    assert not (tmp_path / f"{sha}.extract.json").exists()


def test_a_report_that_keeps_failing_is_left_and_the_next_one_is_read(tmp_path, monkeypatch):
    # review of PR #2478: two failing reports first in the folder must not starve the rest
    bad = _drop(tmp_path, "R1.pdf", b"%PDF-1.4 invented report one")
    good = _drop(tmp_path, "R2.pdf", b"%PDF-1.4 invented report two")
    for _ in range(reader.MAX_TRIES):                   # one report a pass: R1 first by name, failing each time
        _use(monkeypatch, ["not json"])
        reader.run(folder=tmp_path, read_pages=_pages, max_reports=1)
    _use(monkeypatch, [_map_reply(), _sections_reply(CELL)])
    out = reader.run(folder=tmp_path, read_pages=_pages, max_reports=1)
    assert out["left"] == 1 and out["written"] == 1
    assert (tmp_path / f"{good}.extract.json").is_file() and not (tmp_path / f"{bad}.extract.json").exists()


def test_a_failing_reader_still_lets_the_fetch_check_the_hand_readings(monkeypatch):
    from revenuechaser.app import runners

    def boom():
        raise RuntimeError("no writer")

    monkeypatch.setattr(reader, "run", boom)
    calls = []
    monkeypatch.setattr(ingest, "ingest", lambda *, fresh=frozenset(): calls.append(fresh) or {"ok": 1})
    notes = []
    monkeypatch.setattr(runners.ledger, "add_note", notes.append)
    runners.run_credit_report()
    assert calls == [set()] and "the reader failed: no writer" in notes[0] and "ok 1" in notes[0]


def test_the_layout_word_is_read_without_its_case(tmp_path, monkeypatch):
    sha = _drop(tmp_path)
    _use(monkeypatch, [_map_reply(layout=" Numbered"), _sections_reply(CELL)])
    assert reader.run(folder=tmp_path, read_pages=_pages)["written"] == 1
    assert json.loads((tmp_path / f"{sha}.extract.json").read_text(encoding="utf-8"))["report"]["layout"] == "numbered"


def test_a_failure_of_the_box_stops_the_pass_and_counts_no_try(tmp_path, monkeypatch):
    # second review of PR #2478: a missing pdftotext or a gateway outage must not park the reports for good
    sha = _drop(tmp_path)
    _use(monkeypatch, [])

    def no_pdftotext(_pdf):
        raise FileNotFoundError("pdftotext")

    out = reader.run(folder=tmp_path, read_pages=no_pdftotext)
    assert out["stopped"] and out["failed"] == 0 and not (tmp_path / f"{sha}.reader.json").exists()


def test_a_gateway_outage_stops_the_pass_and_counts_no_try(tmp_path, monkeypatch):
    sha = _drop(tmp_path)
    _use(monkeypatch, [llm_jobs.TransientError("503")])
    out = reader.run(folder=tmp_path, read_pages=_pages)
    assert out["stopped"] and out["failed"] == 0 and not (tmp_path / f"{sha}.reader.json").exists()


def test_a_pdf_pdftotext_refuses_is_a_counted_try(tmp_path, monkeypatch):
    # third review of PR #2478: a damaged PDF is the report's fault and must not stop every pass
    import subprocess
    sha = _drop(tmp_path)
    _use(monkeypatch, [])

    def refused(_pdf):
        raise subprocess.CalledProcessError(1, "pdftotext")

    out = reader.run(folder=tmp_path, read_pages=refused)
    assert out["failed"] == 1 and (tmp_path / f"{sha}.reader.json").is_file()


def test_two_copies_of_one_pdf_are_one_report_and_one_try(tmp_path, monkeypatch):
    # outside review of PR #2478: a copy must not spend the report's second try, nor the pass's errors
    bad = _drop(tmp_path, "R1.pdf", b"%PDF-1.4 invented report one")
    _drop(tmp_path, "R1_copy.pdf", b"%PDF-1.4 invented report one")
    good = _drop(tmp_path, "R2.pdf", b"%PDF-1.4 invented report two")
    _use(monkeypatch, ["not json", _map_reply(), _sections_reply(CELL)])
    out = reader.run(folder=tmp_path, read_pages=_pages)
    assert out["failed"] == 1 and out["written"] == 1 and out["waiting_left"] == 1
    assert json.loads((tmp_path / f"{bad}.reader.json").read_text(encoding="utf-8"))["failures"] == 1
    assert (tmp_path / f"{good}.extract.json").is_file()


def test_a_reading_just_written_skips_the_settle_wait(rawstore_tmp_db, monkeypatch):
    import os
    import time
    monkeypatch.setattr(ingest, "SETTLE_SECONDS", 60)
    folder = ingest.inbox()
    sha = _drop(folder)
    old = time.time() - 120
    os.utime(folder / "R1.pdf", (old, old))
    _use(monkeypatch, [_map_reply(), _sections_reply(CELL)])
    out = reader.run(read_pages=_pages)
    reading = folder / f"{sha}.extract.json"
    assert out["written_files"] == [reading]
    assert ingest.ingest(read_pages=_pages)["settling"] == 1
    assert ingest.ingest(read_pages=_pages, fresh={reading})["ok"] == 1


def test_a_unit_word_glued_to_the_token_is_left_out(tmp_path, monkeypatch):
    # deploy run of #2478: EVREN wrote "+5 bp" for the token "+5"
    sha = _drop(tmp_path)
    _use(monkeypatch, [_map_reply(), _sections_reply(dict(CELL, printed="301 bp "),
                                                      dict(CELL, printed="+11 baz puanlık",
                                                           snippet="Yüksek getirili risk primi 301 bp +11 bp"))])
    assert reader.run(folder=tmp_path, read_pages=_pages)["written"] == 1
    got = json.loads((tmp_path / f"{sha}.extract.json").read_text(encoding="utf-8"))
    assert [c["printed"] for c in got["cells"]] == ["301", "+11"]


def _v1_reading(folder, sha, reader_key=True):
    data = {"schema": 1, "report": {"layout": "numbered", "report_date": "2026-01-03", "date_page": 1,
                                    "date_printed": "3 Ocak 2026", "run": "X1"},
            "cells": [CELL, dict(CELL, printed="301 bp")]}
    if reader_key:
        data["reader"] = {"job": reader.JOB, "prompt_version": "credit-reading-v1"}
    (folder / f"{sha}.extract.json").write_text(json.dumps(data), encoding="utf-8")


def test_a_machine_reading_of_an_older_prompt_with_issues_is_read_again_and_a_hand_one_never(rawstore_tmp_db,
                                                                                                monkeypatch):
    folder = ingest.inbox()
    sha = _drop(folder)
    hand = _drop(folder, "R2.pdf", b"%PDF-1.4 invented report two")
    _v1_reading(folder, sha)
    _v1_reading(folder, hand, reader_key=False)
    assert ingest.ingest(read_pages=_pages)["issues"] == 2
    fake = _use(monkeypatch, [_map_reply(), _sections_reply(CELL)])
    out = reader.run(read_pages=_pages)
    assert out["written"] == 1 and len(fake.calls) == 2
    assert ingest.ingest(read_pages=_pages, fresh=set(out["written_files"]))["ok"] == 1
    assert _reports()[sha]["status"] == ingest.OK and _reports()[hand]["status"] == ingest.ISSUES


def test_a_reading_of_ok_status_or_a_worse_re_read_keeps_the_old_file(rawstore_tmp_db, monkeypatch):
    # review of the v2 PR: a stale re-read never replaces a reading with one that passes fewer cells
    folder = ingest.inbox()
    worse = _drop(folder)
    fine = _drop(folder, "R2.pdf", b"%PDF-1.4 invented report two")
    _v1_reading(folder, worse)
    data = json.loads((folder / f"{worse}.extract.json").read_text(encoding="utf-8"))
    (folder / f"{fine}.extract.json").write_text(json.dumps(dict(data, cells=[CELL])), encoding="utf-8")
    assert ingest.ingest(read_pages=_pages)["issues"] == 1
    before = (folder / f"{worse}.extract.json").read_bytes()
    fake = _use(monkeypatch, [_map_reply(layout="other")])
    out = reader.run(read_pages=_pages)
    assert out["written"] == 0 and out["failed"] == 1 and len(fake.calls) == 1   # the ok one is not asked again
    assert (folder / f"{worse}.extract.json").read_bytes() == before
    assert json.loads((folder / f"{worse}.reader.json").read_text(encoding="utf-8"))["failures"] == 1


def _other_reading(folder, sha, prompt_version="credit-reading-v1", reader_key=True):
    data = {"schema": 1, "report": {"layout": "other"}, "cells": []}
    if reader_key:
        data["reader"] = {"job": reader.JOB, "prompt_version": prompt_version}
    (folder / f"{sha}.extract.json").write_text(json.dumps(data), encoding="utf-8")


def test_a_machine_other_layout_reading_of_an_older_prompt_is_read_again_and_a_hand_one_never(rawstore_tmp_db,
                                                                                                  monkeypatch):
    # #2521: a map that wrongly said "other" stayed unread for good, even after a prompt bump
    folder = ingest.inbox()
    sha = _drop(folder)
    hand = _drop(folder, "R2.pdf", b"%PDF-1.4 invented report two")
    _other_reading(folder, sha)
    _other_reading(folder, hand, reader_key=False)
    assert ingest.ingest(read_pages=_pages)[ingest.OTHER_LAYOUT] == 2
    fake = _use(monkeypatch, [_map_reply(), _sections_reply(CELL)])
    out = reader.run(read_pages=_pages)
    assert out["written"] == 1 and len(fake.calls) == 2
    assert ingest.ingest(read_pages=_pages, fresh=set(out["written_files"]))["ok"] == 1
    assert _reports()[sha]["status"] == ingest.OK and _reports()[hand]["status"] == ingest.OTHER_LAYOUT


def test_an_other_layout_reading_read_again_as_other_is_rewritten_once(rawstore_tmp_db, monkeypatch):
    folder = ingest.inbox()
    sha = _drop(folder)
    _other_reading(folder, sha)
    ingest.ingest(read_pages=_pages)
    _use(monkeypatch, [_map_reply(layout="other", sections={})])
    assert reader.run(read_pages=_pages)["written"] == 1
    got = json.loads((folder / f"{sha}.extract.json").read_text(encoding="utf-8"))
    assert got["reader"]["prompt_version"] == reader.PROMPT_VERSION
    ingest.ingest(read_pages=_pages)
    fake = _use(monkeypatch, [])
    assert reader.run(read_pages=_pages)["written"] == 0 and fake.calls == []


def test_an_other_layout_reading_of_the_current_prompt_is_not_read_again(rawstore_tmp_db, monkeypatch):
    folder = ingest.inbox()
    sha = _drop(folder)
    _other_reading(folder, sha, prompt_version=reader.PROMPT_VERSION)
    ingest.ingest(read_pages=_pages)
    fake = _use(monkeypatch, [])
    assert reader.run(read_pages=_pages)["written"] == 0 and fake.calls == []


def _machine(prompt):
    return {"schema": 1, "report": {"layout": "other"}, "cells": [], "reader": {"job": reader.JOB, "prompt_version": prompt}}


@pytest.mark.parametrize("status, reading, failures, does", [
    (ingest.WAITING, None, 0, "read"),
    (ingest.WAITING, None, 1, "read"),
    (ingest.WAITING, None, reader.MAX_TRIES, "left"),
    (ingest.WAITING, {"cells": []}, 0, "check"),                             # a hand reading arrived since the last pass
    (ingest.WAITING, {"cells": []}, reader.MAX_TRIES, "check"),
    (ingest.UNREADABLE, {"cells": []}, 0, "check"),
    (ingest.UNREADABLE, _machine("credit-reading-v0"), 1, "read"),
    (ingest.UNREADABLE, _machine("credit-reading-v0"), reader.MAX_TRIES, "check"),
    (ingest.OTHER_LAYOUT, _machine(reader.PROMPT_VERSION), 0, "nothing"),
    (ingest.OTHER_LAYOUT, _machine("credit-reading-v0"), 0, "read"),
    (ingest.OTHER_LAYOUT, _machine("credit-reading-v0"), reader.MAX_TRIES, "nothing"),
])
def test_the_next_try_of_a_skipped_report_is_what_the_pass_would_do(tmp_path, status, reading, failures, does):
    sha = _drop(tmp_path)
    if reading is not None:
        (tmp_path / f"{sha}.extract.json").write_text(json.dumps(reading), encoding="utf-8")
    if failures:
        (tmp_path / f"{sha}.reader.json").write_text(json.dumps(
            {"prompt_version": reader.PROMPT_VERSION, "failures": failures, "error": "no cells"}), encoding="utf-8")
    [got] = reader.next_tries([{"sha256": sha, "status": status}], tmp_path)
    assert got == {"does": does, "failures": failures, "error": "no cells" if failures else None}


def test_a_renamed_pdf_is_still_read_by_the_next_pass(rawstore_tmp_db, monkeypatch):
    """A report is its bytes: the stored name is the old one, and the pass reads it all the same."""
    folder = ingest.inbox()
    sha = _drop(folder)
    assert ingest.ingest(read_pages=_pages)["waiting"] == 1
    (folder / "R1.pdf").rename(folder / "R9.pdf")
    assert reader.next_tries([_reports()[sha]])[0]["does"] == "read"
    _use(monkeypatch, [_map_reply(), _sections_reply(CELL)])
    assert reader.run(read_pages=_pages)["written"] == 1


def test_a_pdf_replaced_under_its_name_or_taken_away_has_no_next_try(rawstore_tmp_db):
    folder = ingest.inbox()
    sha = _drop(folder)
    ingest.ingest(read_pages=_pages)
    new = _drop(folder, data=b"%PDF-1.4 other invented bytes")
    ingest.ingest(read_pages=_pages)
    stored = _reports()
    assert [t["does"] for t in reader.next_tries([stored[sha], stored[new]])] == ["gone", "read"]
    (folder / "R1.pdf").unlink()
    assert reader.next_tries([stored[new]])[0]["does"] == "gone"


def test_a_backup_writer_finishes_the_report_and_the_reading_names_both_models(tmp_path, monkeypatch):
    """avo, 28 Dec 2026 23:44: every model call may have a backup, this one too."""
    from revenuechaser.core import llm_writers
    from revenuechaser.core.providers import deepseek
    sha = _drop(tmp_path)
    _use(monkeypatch, [_map_reply(), llm_jobs.TransientError("EVREN HTTP 503")])
    second = FakeClient([_sections_reply(CELL)])
    monkeypatch.setenv("LITELLM_RC_KEY", "sentinel")
    monkeypatch.setattr(llm_jobs, "backup", lambda job: ("deepseek", "deepseek-v4-flash-think"))
    monkeypatch.setattr(llm_writers, "client", lambda slug: second)
    monkeypatch.setattr(deepseek, "peak_blocked", lambda now=None: False)
    out = reader.run(folder=tmp_path, read_pages=_pages)
    assert (out["written"], out["stopped"], out["provider"]) == (1, None, "deepseek")
    got = json.loads((tmp_path / f"{sha}.extract.json").read_text(encoding="utf-8"))
    assert got["reader"]["model"] == "evren-x, deepseek-v4-flash-think" and got["reader"]["calls"] == 2
