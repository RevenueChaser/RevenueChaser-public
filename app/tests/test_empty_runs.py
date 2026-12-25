"""A run that finds nothing must SAY so — and still write its artifact.

The old ``run_earnings_range`` returned early when the calendar was empty: the
job reported success, the stable HTML was never written, and the tab silently
did not change. "Load Earnings Today" on a Saturday looked like a broken button.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.app import runners
from revenuechaser.app.jobs import JobMessage


@pytest.fixture
def latest(tmp_path, monkeypatch):
    """Redirect the stable v1 artifact into a temp dir."""
    path = tmp_path / "earnings_radar_latest.html"
    monkeypatch.setattr(runners, "EARNINGS_LATEST", path)
    return path


def _no_events(monkeypatch):
    monkeypatch.setattr(runners, "_fetch_calendar_range", lambda s, e: ([], {}))


class TestEmptyEarningsRange:
    def test_signals_the_caller_instead_of_reporting_plain_success(self, latest, monkeypatch):
        _no_events(monkeypatch)
        with pytest.raises(JobMessage) as exc:
            runners.run_earnings_range(None, date(2026, 9, 5), date(2026, 9, 5))
        assert "No earnings events" in exc.value.message

    def test_writes_the_artifact_so_the_tab_visibly_updates(self, latest, monkeypatch):
        _no_events(monkeypatch)
        with pytest.raises(JobMessage):
            runners.run_earnings_range(None, date(2026, 9, 5), date(2026, 9, 5))
        assert latest.exists()
        html = latest.read_text(encoding="utf-8")
        assert "No earnings events scheduled for 2026-09-05" in html
        assert "Earnings Radar" in html

    def test_weekend_says_it_is_a_weekend(self, latest, monkeypatch):
        _no_events(monkeypatch)
        with pytest.raises(JobMessage):
            runners.run_earnings_range(None, date(2026, 9, 5), date(2026, 9, 5))
        assert "weekend" in latest.read_text(encoding="utf-8")

    def test_weekday_suggests_checking_the_range_or_the_stored_calendar(self, latest, monkeypatch):
        _no_events(monkeypatch)
        with pytest.raises(JobMessage):
            runners.run_earnings_range(None, date(2026, 9, 3), date(2026, 9, 3))
        html = latest.read_text(encoding="utf-8")
        assert "weekend" not in html
        assert "stored calendar" in html and "Unusual Whales" not in html

    def test_a_range_is_reported_as_a_range(self, latest, monkeypatch):
        _no_events(monkeypatch)
        with pytest.raises(JobMessage) as exc:
            runners.run_earnings_range(None, date(2026, 9, 7), date(2026, 9, 11))
        assert "2026-09-07 → 2026-09-11" in exc.value.message

    def test_a_page_with_companies_is_left_as_it_was(self, latest, monkeypatch):
        """avo, 25 Dec 2026 (#2873): picking a day without a report must not empty the board."""
        page = '<html><div class="sub">40 events · 3 bullish</div></html>'
        latest.write_text(page, encoding="utf-8")
        _no_events(monkeypatch)
        with pytest.raises(JobMessage) as exc:
            runners.run_earnings_range(None, date(2026, 9, 5), date(2026, 9, 5))
        assert latest.read_text(encoding="utf-8") == page
        assert exc.value.message.endswith("The board was left as it was, with 40 companies.")
        latest.unlink()                                        # with no page, or an empty one, the reason is still written
        for day in (date(2026, 9, 5), date(2026, 9, 3)):
            with pytest.raises(JobMessage):
                runners.run_earnings_range(None, day, day)
        assert "2026-09-03" in latest.read_text(encoding="utf-8")


class TestNoEventsText:
    def test_weekend_hint_only_for_a_single_weekend_day(self):
        _, hint = runners._no_events_text(date(2026, 9, 5), date(2026, 9, 5))
        assert "weekend" in hint
        # A range that merely spans a weekend is not itself a weekend problem.
        _, hint = runners._no_events_text(date(2026, 9, 4), date(2026, 9, 7))
        assert "weekend" not in hint

    def test_sunday_counts_as_a_weekend(self):
        _, hint = runners._no_events_text(date(2026, 9, 6), date(2026, 9, 6))
        assert "weekend" in hint

    def test_sparse_days_are_listed_not_a_range(self):
        msg, _ = runners._no_events_text_days([date(2026, 9, 7), date(2026, 9, 9)])
        assert "2026-09-07, 2026-09-09" in msg
        assert "→" not in msg

    def test_contiguous_days_still_use_a_range(self):
        msg, _ = runners._no_events_text_days([date(2026, 9, 7), date(2026, 9, 8), date(2026, 9, 9)])
        assert "2026-09-07 → 2026-09-09" in msg


class TestCoerceEarningsDays:
    def test_dates_string_is_sorted_unique(self):
        assert runners._coerce_earnings_days(dates="2026-09-11,2026-09-07,2026-09-07") == [
            date(2026, 9, 7), date(2026, 9, 11),
        ]

    def test_start_end_expands_a_contiguous_span(self):
        assert runners._coerce_earnings_days(start=date(2026, 9, 7), end=date(2026, 9, 9)) == [
            date(2026, 9, 7), date(2026, 9, 8), date(2026, 9, 9),
        ]


class TestFetchCalendarDays:
    @staticmethod
    def _serve(monkeypatch, days):
        """The served calendar answers one event per day and session it is asked for, weekend days included."""
        from revenuechaser.module_earnings_radar import stored_inputs
        pairs = {(d, s): [{"symbol": f"T{d.day}{s[0]}"}] for d in days for s in ("premarket", "afterhours")}
        monkeypatch.setattr(stored_inputs, "av_calendar_items", lambda asked, today=None: (pairs, None))

    def test_only_requested_weekdays_are_read(self, monkeypatch):
        days = [date(2026, 9, 7), date(2026, 9, 9), date(2026, 9, 11)]
        self._serve(monkeypatch, days)
        events, _ = runners._fetch_calendar_days(days)
        assert sorted({e["earnings_date"] for e in events}) == days
        assert len(events) == 6 and runners._CALENDAR_SOURCES["av"] == 6

    def test_weekends_in_the_list_are_skipped(self, monkeypatch):
        days = [date(2026, 9, 5), date(2026, 9, 7)]
        self._serve(monkeypatch, days)
        events, _ = runners._fetch_calendar_days(days)
        assert [e["earnings_date"] for e in events] == [date(2026, 9, 7), date(2026, 9, 7)]


class TestEmptyDiscreteDates:
    def test_sparse_empty_run_lists_the_days(self, latest, monkeypatch):
        monkeypatch.setattr(runners, "_fetch_calendar_days", lambda days: ([], {}))
        with pytest.raises(JobMessage) as exc:
            runners.run_earnings_range(None, dates=[date(2026, 9, 7), date(2026, 9, 9)])
        assert "2026-09-07, 2026-09-09" in exc.value.message
        assert "→" not in exc.value.message


class TestEmptyBoardRender:
    def test_is_valid_standalone_html_with_a_timestamp(self, tmp_path):
        p = runners._write_empty_board(tmp_path / "b.html", "T", "M", "H")
        html = p.read_text(encoding="utf-8")
        assert html.startswith("<!DOCTYPE html>")
        assert "<title>T</title>" in html
        assert "M" in html and "H" in html
        assert "Generated " in html

    def test_creates_missing_parent_directories(self, tmp_path):
        p = runners._write_empty_board(tmp_path / "deep" / "x" / "b.html", "T", "M")
        assert p.exists()


class TestEmptyBoardTheme:
    """The empty page (LEAPS, Watch lists, Earnings Radar, "Loading universe…") is on the shared design system:
    it ships ``THEME_CSS`` / ``THEME_JS``, so it follows the shell's Light / Auto / Dark switch, and it keeps no
    palette of its own (it used to hard-code a dark GitHub palette, #0d1117 / #c9d1d9 / #58a6ff)."""

    def _template(self):
        from revenuechaser.core import templating
        return (templating.TEMPLATES_DIR / "empty_board.html.j2").read_text(encoding="utf-8")

    def test_the_template_has_no_palette_of_its_own(self):
        import re
        leftovers = re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", self._template())
        assert not leftovers, f"{sorted(set(leftovers))} should be theme tokens, not literals"

    def test_every_token_it_reads_is_defined(self):
        import re
        from revenuechaser.core import reporting_common as rc
        names = set(re.findall(r"var\(--([a-z0-9-]+)", self._template()))
        unknown = names - set(rc.THEME_TOKENS["dark"]) - set(rc.THEME_SCALE)
        assert names and not unknown, f"{sorted(unknown)} is read but no theme defines it"

    def test_the_rendered_page_carries_both_schemes_and_the_switch(self, tmp_path):
        from revenuechaser.core import reporting_common as rc
        html = runners._write_empty_board(tmp_path / "b.html", "T", "M", "H").read_text(encoding="utf-8")
        assert rc.THEME_CSS in html, "the page must carry the shared palette, light block included"
        assert rc.THEME_JS in html, "the page must apply the stored theme before it draws"
