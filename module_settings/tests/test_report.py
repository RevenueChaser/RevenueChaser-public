"""The Settings page's renderer: the job poller, the Automations panel, the Ticker lookup, the coverage cell and the tabs."""
from __future__ import annotations

import pytest

from revenuechaser.module_settings import report


def _run_verdicts(js: str, cases: list) -> list:
    """Extract ``settingsJobVerdict`` from ``js`` and run it under node."""
    import json
    import re
    import shutil
    import subprocess
    import pytest
    if shutil.which("node") is None:
        pytest.skip("node not on PATH")
    m = re.search(r"function settingsJobVerdict\(.*?\n}\n", js, re.S)
    assert m, "settingsJobVerdict not found in the Settings JS"
    script = m.group(0) + "\nvar cases = %s;\nconsole.log(JSON.stringify(cases.map(settingsJobVerdict)));\n" % json.dumps(cases)
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True,
                         encoding="utf-8", check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


class TestJobVerdict:
    def test_every_status_maps_truthfully(self):
        cases = [
            {"ok": True, "job": {"status": "queued"}},
            {"ok": True, "job": {"status": "running"}},
            {"ok": True, "job": {"status": "done", "message": "3 caps filled"}},
            {"ok": True, "job": {"status": "error", "error": "boom"}},
            {"ok": True, "job": {"status": "cancelled"}},
            {"ok": True, "job": {"status": "weird"}},
            {"ok": False, "error": "unknown job"},
            {},
        ]
        got = _run_verdicts(report.JS, cases)
        states = [g["state"] for g in got]
        assert states == ["poll", "poll", "done", "error", "error", "error",
                          "error", "error"], got
        assert got[0]["text"] == "Queued…"
        assert got[1]["text"] == "Running…"
        assert got[2]["text"] == "3 caps filled"
        assert got[3]["text"] == "boom"
        assert got[4]["text"] == "Cancelled"
        assert got[5]["text"] == "Unknown job status: weird"
        assert "Job not found" in got[6]["text"]
        assert "Job not found" in got[7]["text"]

    def test_done_and_error_fall_back_to_defaults(self):
        got = _run_verdicts(report.JS, [
            {"ok": True, "job": {"status": "done"}},
            {"ok": True, "job": {"status": "error"}},
        ])
        assert got == [{"state": "done", "text": "Done"},
                       {"state": "error", "text": "Error"}]

    def test_poller_uses_the_verdict(self):
        assert "settingsJobVerdict(d)" in report.JS


# ── G6a (#124): the board inputs in the Data Flow artifact's language ────────
# One line per store table the board reads: provider → dataset → store file, with the dataset's
# coverage beside it. The facts come from the registry and from the rows ``collect()`` already
# built, so rendering asks the store nothing.


def test_every_provider_the_registry_can_name_is_written_in_words():
    """The copy rule: a source code such as ``finra/cftc`` never reaches the page."""
    from revenuechaser.core import datasets

    for source in datasets.Source:
        words = report._provider_name(source)
        assert words and words != source.value, (source, words)
        assert words == report.source_words(source.value), (
            "the board rows and the diagram read one provider-name list")


class TestJobPoller:

    def test_one_shared_verdict_function(self):
        from revenuechaser.core import reporting_common as rc
        assert "function settingsJobVerdict(" in rc.JOB_JS
        assert "function settingsJobVerdict(" in report.JS
        assert report.JS.count("function settingsJobVerdict(") == 1


# ── funnel note + type rows on the Board inputs card (#87) ───────────────────


def test_the_note_row_has_its_own_style():
    assert ".frow2.note" in report.CSS


# --- Automations panel (#130) ------------------------------------------------------

def _autos():
    from revenuechaser.core import automations
    return automations.static_rows()


def test_an_empty_automations_list_says_so():
    html = _render_rows([])
    assert "No scheduled tasks are registered." in html
    assert "<details" not in html


def test_the_panel_uses_rcesc_and_never_the_drill_escaper():
    start = report.AUTOMATIONS_JS
    assert "rcEsc(" in start and "tcEsc" not in start
    assert "innerHTML" in start


def test_confirm_names_the_task_for_install_remove_and_run():
    js = report.AUTOMATIONS_JS
    for verb in ("install", "remove", "run"):
        assert f"'{verb}'" in js
    assert "confirm(" in js


def _render_rows(rows: list, available: bool = True) -> str:
    import json
    import shutil
    import subprocess
    import pytest
    from revenuechaser.core import html_safe
    if shutil.which("node") is None:
        pytest.skip("node not on PATH")
    script = (html_safe.ESC_JS + report.AUTOMATIONS_JS +
              "\nconsole.log(JSON.stringify(autoTableHtml(%s, %s)));\n"
              % (json.dumps(rows), json.dumps(available)))
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True,
                         encoding="utf-8", check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_renderer_escapes_every_field_of_a_hostile_row():
    bad = "<img src=x onerror=__x(1)>"
    row = {k: bad for k in ("name", "label", "schedule", "command", "settings", "log_path",
                            "description", "state", "result_text", "result_kind",
                            "last_run", "next_run", "last_success_age")}
    row.update(tables_written=[bad], log_tail=[bad], missed_runs=bad)
    html = _render_rows([row])
    assert "<img" not in html and "&lt;img" in html


def test_renderer_buttons_follow_the_state():
    rows = [dict(_autos()[0], state=s) for s in
            ("not_installed", "enabled", "disabled", "running", "unavailable", "weird")]
    out = [_render_rows([r]) for r in rows]
    acts = lambda h: sorted(set(__import__("re").findall(r'data-act="(\w+)"', h)))  # noqa: E731
    assert acts(out[0]) == ["install"]
    assert acts(out[1]) == ["disable", "remove", "run"]
    assert acts(out[2]) == ["enable", "remove"]
    assert acts(out[3]) == [] and acts(out[4]) == [] and acts(out[5]) == []


def test_renderer_shows_neutral_not_red_for_a_task_that_never_ran():
    row = dict(_autos()[0], state="enabled", result_kind="neutral", result_text="not run yet")
    html = _render_rows([row])
    assert "not run yet" in html and "st-bad" not in html
    red = _render_rows([dict(row, result_kind="red", result_text="failed (0x1)")])
    assert "st-bad" in red


def test_rows_without_live_state_show_checking():
    assert "checking" in _render_rows(_autos()).lower()


def test_renderer_escapes_a_hostile_name_inside_data_name():
    bad = 'x" onmouseover="__x(1)" y="<img src=x onerror=__x(2)>'
    html = _render_rows([dict(_autos()[0], name=bad, state="enabled")])
    assert 'data-name="x&quot; onmouseover=&quot;__x(1)&quot;' in html
    assert "<img" not in html


def test_error_state_is_red_and_offers_no_button():
    row = dict(_autos()[0], state="error", result_kind="red",
               result_text="unreadable scheduler answer")
    html = _render_rows([row])
    assert "st-bad" in html and "Scheduler error" in html
    assert "data-act" not in html


# --- G10 (#124): one line per automation, the rest behind a click -------------------

def _one_line(html: str) -> str:
    """The closed line of the first automation: the whole ``<summary>`` element."""
    start = html.index("<summary>")
    return html[start:html.index("</summary>", start) + len("</summary>")]


def _behind_the_click(html: str) -> str:
    """Everything after the first automation's closed line: what opening it shows."""
    return html[html.index("</summary>") + len("</summary>"):]


def _live_row(**fields) -> dict:
    """The first registry row as the poll returns it: installed, last run ok, next run known."""
    row = dict(_autos()[0], state="enabled", result_kind="ok", result_text="ok",
               last_run="2026-10-23T04:00:05", next_run="2026-10-24T04:00:00",
               missed_runs=0, last_success_age="8 h ago", log_tail=[])
    row.update(fields)
    return row


def test_the_automation_line_carries_its_name_schedule_state_result_and_next_run():
    line = _one_line(_render_rows([_live_row()]))
    first = _autos()[0]
    assert first["label"] in line and first["name"] in line
    # The closed line carries the clock part only (autoWhen): a weekly row's day list reads in the detail.
    import re
    assert re.sub(r"^weekly\s+.*?\s(\d{1,2}:\d{2}\s+\(local\))$", r"weekly \1", first["schedule"]) in line
    assert "Enabled" in line
    assert "last result: ok" in line
    assert "next run: 2026-10-24 04:00" in line


def test_a_task_that_is_not_installed_shows_its_state_and_no_dash_result():
    row = dict(_autos()[0], state="not_installed", result_kind="none", result_text="—",
               last_run=None, next_run=None, missed_runs=0, last_success_age="never")
    line = _one_line(_render_rows([row]))
    assert "Not installed" in line
    assert "last result" not in line and "next run" not in line


def test_the_automation_line_leaves_the_long_text_behind_the_click():
    auto = _autos()[0]
    line = _one_line(_render_rows([_live_row()]))
    assert auto["description"][:60] not in line
    assert auto["command"] not in line
    assert auto["settings"] not in line
    assert auto["log_path"] not in line


def test_the_expanded_part_keeps_the_description_command_and_run_conditions_word_for_word():
    auto = _autos()[0]
    opened = _behind_the_click(_render_rows([_live_row()]))
    esc_js = lambda t: str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#39;")  # noqa: E731
    assert esc_js(auto["description"]) in opened
    assert esc_js(auto["command"]) in opened
    assert esc_js(auto["settings"]) in opened
    assert esc_js(auto["schedule"]) in opened
    assert "What it does" in opened and "Command" in opened and "Run conditions" in opened


def test_every_automation_is_a_closed_details_row_with_its_own_id():
    html = _render_rows(_autos())
    for auto in _autos():
        assert f'<details class="auto-item" id="auto-{auto["name"]}">' in html
    assert html.count("<details") == html.count("</details>") == len(_autos())


def test_the_line_opens_from_the_keyboard_without_a_click_handler():
    line = _one_line(_render_rows([_live_row()]))
    assert line.startswith("<summary>") and "onclick" not in line and "onkeydown" not in line


def test_the_buttons_are_behind_the_click():
    html = _render_rows([_live_row()])
    assert "data-act" not in _one_line(html)
    assert 'data-act="run"' in _behind_the_click(html)


def test_the_automation_line_escapes_hostile_schedule_result_and_next_run():
    bad = "<img src=x onerror=__x(1)>"
    line = _one_line(_render_rows([_live_row(schedule=bad, result_text=bad, next_run=bad)]))
    assert "<img" not in line and line.count("&lt;img") == 3


def _drill_rows(detail: dict) -> str:
    """``drillFill(payload)`` run in node: the helpers of ``DRILL_JS`` without the DOM wiring at its end."""
    import json
    import shutil
    import subprocess
    import pytest
    from revenuechaser.core import html_safe
    if shutil.which("node") is None:
        pytest.skip("node not on PATH")
    helpers = report.DRILL_JS[:report.DRILL_JS.index("function onDrillPick")]
    script = (html_safe.ESC_JS + helpers +
              "\nconsole.log(JSON.stringify(drillFill(%s)));\n" % json.dumps(detail))
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True,
                         encoding="utf-8", check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_the_lookup_shows_both_ends_of_each_range():
    """avo, 11 Nov 2026: "ne zamandan kaldigini" — the first day, not only the newest."""
    html = _drill_rows({"ticker": "MU", "name": "Micron", "files": [
        {"kind": "prices", "name": "prices.duckdb", "title": "Prices and shares", "looked_at": 4,
         "tables": [{"table": "price_bar_daily", "rows": 2, "first": "2021-01-04", "last": "2026-11-10"}]}]})
    assert '<span class="dlbl">price_bar_daily</span>' in html
    assert "2 rows · 2021-01-04 → 2026-11-10" in html
    assert "Prices and shares" in html, "the group is headed by what the file is for"


def test_a_table_with_no_date_shows_its_row_count_alone():
    html = _drill_rows({"ticker": "MU", "files": [
        {"kind": "ownership", "name": "ownership.duckdb", "title": "Who owns it", "looked_at": 2,
         "tables": [{"table": "ibkr_shortable", "rows": 1, "first": None, "last": None}]}]})
    assert "1 row · no date kept" in html


def test_a_delisted_table_says_that_its_rows_are_another_companys():
    html = _drill_rows({"ticker": "META", "files": [
        {"kind": "delisted", "name": "delisted.duckdb", "title": "Delisted", "looked_at": 2,
         "tables": [{"table": "delisted_price_bar_daily", "rows": 2747, "first": "1991-06-05", "last": "2002-04-25",
                     "note": "another company that used this ticker until 2002"}]}]})
    assert "2747 rows · 1991-06-05 → 2002-04-25 · another company that used this ticker until 2002" in html


def test_a_file_that_holds_nothing_for_the_name_says_how_many_tables_were_asked():
    """#715, compact: the files holding nothing share one short group instead of a group each."""
    html = _drill_rows({"ticker": "MU", "files": [
        {"kind": "options", "name": "options.duckdb", "title": "Options", "looked_at": 7, "tables": []}]})
    assert 'id="drill-empty"' in html and "Options" in html
    assert "nothing stored · 7 tables asked" in html


def test_a_missing_file_is_a_line_not_an_empty_group():
    html = _drill_rows({"ticker": "MU", "files": [
        {"kind": "options", "name": "options.duckdb", "title": "Options", "looked_at": 0, "tables": [],
         "error": "no options.duckdb yet"}]})
    assert "no options.duckdb yet" in html


def test_a_table_that_could_not_be_read_says_so_by_name():
    html = _drill_rows({"ticker": "MU", "files": [
        {"kind": "prices", "name": "prices.duckdb", "title": "Prices", "looked_at": 1,
         "tables": [{"table": "price_bar_daily", "rows": None, "error": "IOError: locked"}]}]})
    assert "could not read — IOError: locked" in html


def test_the_lookup_shows_the_identifiers_on_one_line_and_skips_the_empty_ones():
    """avo, 11 Nov 2026 ("daha compact"): one wrapped line of chips, and no row for a field we do not have."""
    html = _drill_rows({"ticker": "MU", "cik": "0000723125", "figi": "BBG000BLNNH6",
                        "security_id": "sec:7", "cusip": None, "isin": None, "files": []})
    assert '<div class="dident">' in html
    assert '<span class="dlbl">CIK</span> 0000723125' in html
    assert '<span class="dlbl">FIGI</span> BBG000BLNNH6' in html
    assert '<span class="dlbl">id</span> sec:7' in html
    assert "CUSIP" not in html and "ISIN" not in html, "a field with no value takes no room"
    rich = _drill_rows({"name": "Micron", "sector": "Technology", "industry": "Semiconductors", "files": []})
    assert "Technology" in rich and "Semiconductors" in rich and "Micron" in rich


def test_the_lookup_escapes_a_hostile_identifier_and_table_name():
    bad = "<img src=x onerror=__x(1)>"
    html = _drill_rows({"ticker": "MU", "cik": bad, "figi": bad, "cusip": bad, "isin": bad, "files": [
        {"kind": "prices", "name": bad, "title": bad, "looked_at": 1,
         "tables": [{"table": bad, "rows": 1, "first": None, "last": None}]}]})
    assert "<img" not in html and html.count("&lt;img") >= 5


def test_the_lookup_errors_are_listed_once_and_only_when_there_are_any():
    assert 'id="drill-errors"' not in _drill_rows({"ticker": "MU", "files": [], "errors": []})
    html = _drill_rows({"ticker": "MU", "files": [], "errors": ["options: RuntimeError: disk gone"]})
    assert 'id="drill-errors"' in html and "options: RuntimeError: disk gone" in html


def test_panel_posts_send_the_panel_header():
    assert "'X-RC-Panel': 'automations'" in report.AUTOMATIONS_JS


def test_every_registry_source_is_spelled_out_in_words():
    """avo's copy rule: no 'uw' or 'sec' shorthand on the board. Every provider value the registry can carry has
    plain words, and none of them is the raw short form."""
    from revenuechaser.core import datasets
    for source in datasets.Source:
        words = report.source_words(source.value)
        assert source.value in report.SOURCE_WORDS, source.value
        assert words != source.value
        assert len(words) > 3
    assert report.source_words("something-new") == "something-new"


def test_the_tabs_map_data_and_health_and_old_choices_land_on_them():
    assert report.SETTINGS_TABS["tabs"] == {"data": "panel-data", "health": "panel-health", "logs": "panel-logs"}
    assert report.SETTINGS_TABS["first"] == "data" and "show(start || FIRST, false)" in report.TABS_JS
    # a viewer whose remembered tab is the Watch lists one (12 Nov 2026 only) lands on Database
    assert report.SETTINGS_TABS["aliases"] == {"fetch": "data", "needs": "data", "live": "health", "watch": "data"}
    assert "CFG.aliases[name]" in report.TABS_JS


def test_a_row_the_server_timer_runs_has_no_button_and_names_its_unit():
    """16 Nov 2026: on homesrv the timers are system units; the panel shows their state and offers no press."""
    opened = _behind_the_click(_render_rows([_live_row(managed="system", unit="life-rc-sec-read")]))
    assert "auto-btn" not in opened
    assert "the server timer" in opened and "life-rc-sec-read.timer" in opened
    assert "auto-btn" in _behind_the_click(_render_rows([_live_row()]))


# ── the coverage cell and the store pill of a board card (#124) ──────────────
def test_the_coverage_cell_draws_a_bar_before_its_honest_label():
    """A thin bar with its percentage beside it: the number stays text, so colour is not the signal."""
    html = report._coverage_cell({"coverage": {"fraction": 0.9, "label": "812 / 905 (90%)"}})
    assert html == ('<span class="covbar st-warn" role="img" aria-label="coverage 90 percent">'
                    '<span style="width:90%"></span></span>812 / 905 (90%)')


@pytest.mark.parametrize("label", ["n/a", "unknown"])
def test_a_coverage_with_no_population_reads_muted_and_draws_no_bar(label):
    """No population is a hole in the denominator, not a red failure and not 0%."""
    assert report._coverage_cell({"coverage": {"fraction": None, "label": label}}) == f'<span class="muted">{label}</span>'


def test_a_coverage_error_stays_red():
    html = report._coverage_cell({"coverage": {"fraction": None, "label": "error", "problems": []}})
    assert html == '<span class="warnv">error</span>'


def test_over_100_percent_draws_a_full_bar_and_keeps_the_real_number():
    html = report._coverage_cell({"coverage": {"fraction": 1.24, "label": "1,122 / 905 (124%)"}})
    assert '<span style="width:100%"></span>' in html and 'aria-label="coverage 100 percent"' in html
    assert html.endswith("1,122 / 905 (124%)"), "the text stays honest above 100%"


@pytest.mark.parametrize("fraction, band", [(0.69, "st-bad"), (0.70, "st-warn"),
                                            (0.94, "st-warn"), (0.95, "st-ok")])
def test_the_bar_colour_follows_the_coverage_band(fraction, band):
    assert report._cov_bar(fraction)[0] == band


@pytest.mark.parametrize("db", [None, "", "<img src=x onerror=__x(1)>"])
def test_a_store_file_outside_the_palette_draws_no_pill(db):
    assert report._db_pill(db) == ""


def test_the_page_carries_no_script_for_a_table_it_does_not_draw():
    """The old inventory's filters, groups and detail rows left with the table (#3082)."""
    for gone in ("settingsFilter", "settingsGroupRows", "settingsDetail", "inv-table"):
        assert gone not in report.JS, gone
