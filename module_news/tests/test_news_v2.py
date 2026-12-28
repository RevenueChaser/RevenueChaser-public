"""What v2's News screen reads (``/api/news/v2`` and its picker): v1's page as data, in v1's words, and nothing else."""
from __future__ import annotations

import html
import json
import re
from datetime import date
from pathlib import Path

import pytest

from revenuechaser.app import dashboard
from revenuechaser.module_news import headlines, report, v2_split
from revenuechaser.module_news.tests import news_rows
from revenuechaser.module_news.tests.news_rows import NOW

SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "news" / "news.sample.json"


@pytest.fixture
def seeded(monkeypatch):
    news_rows.seed(monkeypatch)


def _text(markup: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", markup)).split())


def _rows(markup: str) -> list[str]:
    return [_text(li) for li in re.findall(r"<li\b.*?</li>", markup, re.S)]


def _between(page: str, start: str, end: str) -> str:
    return page.split(start, 1)[1].split(end, 1)[0]


def test_the_calendar_is_v1s_page_row_by_row(seeded):
    page, body = report.render_html(NOW), v2_split.answer(NOW)
    c = body["calendar"]
    assert f'{body["eyebrow"]}</div><h1>{body["title"]}</h1>' in page and body["sub"] in _text(page) and body["updated"] in page
    strip = re.findall(r'data-day="([^"]*)" onclick="newsDay\(this\)" aria-pressed="(\w+)" aria-label="([^"]*)"', page)
    assert strip == [(d["day"], "true" if d["day"] == body["today"] else "false",
                      f'{d["label"]}: {d["econ"]} releases, {d["fda"]} FDA catalysts') for d in c["week"]]
    econ = _between(page, 'id="cal-econ"', 'id="cal-fda"')
    assert _rows(econ) == [f'{e["t"]} {e["kind"]} {e["dots"]} {e["event"]} Forecast {e["forecast"]} Previous {e["prev"]}'
                           for e in c["econ"]["rows"]]
    assert re.findall(r'<li class="ev[^"]*"(?: data-past="1")? data-day="([^"]*)"', econ) == [e["day"] for e in c["econ"]["rows"]]
    assert [e["past"] for e in c["econ"]["rows"]] == ['data-past="1"' in li for li in re.findall(r"<li[^>]*>", econ)]
    assert [e["highlight"] for e in c["econ"]["rows"]] == ["ev hl" in li for li in re.findall(r"<li[^>]*>", econ)]
    assert f'data-ts="{c["econ"]["next"]["ts"]:.0f}"' in econ and c["econ"]["empty"] in econ
    assert _text(econ).split("Coming in ")[1].startswith(f'1:30:00 · {c["econ"]["next"]["event"]} {c["econ"]["next"]["when"]}')
    fda = _between(page, 'id="cal-fda"', 'id="cal-earn"')
    assert _rows(fda) == [" ".join(x for x in (
        e["t"], "FDA", e["dots"], "" if e["dated"] else "no day yet", e["event"], e["sub"], "Indication", e["indication"],
        "Status", e["status"]) if x) for e in c["fda"]["rows"] + c["fda"]["undated"]]
    assert "Coming in {clock} · {event} {when}".format(**c["fda"]["next"]) in _text(fda)


def test_earnings_ipos_and_the_highlight_are_v1s(seeded):
    page, body = report.render_html(NOW), v2_split.answer(NOW)
    e, i, hl = body["calendar"]["earnings"], body["calendar"]["ipo"], body["highlight"]
    earn, ipo = _between(page, 'id="cal-earn"', 'id="cal-ipo"'), _between(page, 'id="cal-ipo"', 'id="pg-heads"')
    for words in (e["title"], e["count"], e["note"], *(f'{d["label"]} {d["count"]}' for d in e["days"])):
        assert words in _text(earn), words
    assert _rows(earn) == [f'{r["ticker"]} {r["company"]} {r["when"]}' for d in e["days"] for r in d["rows"]]
    assert e["names"] == 3 and [len(d["rows"]) for d in e["days"]] == [0, 1, 0, 2, 0]
    assert _rows(ipo) == [" ".join(x for x in (r["t"], "IPO", r["name"], r["sub"], "Price", r["price"], "Deal", r["deal"]) if x)
                          for g in i["groups"] for r in g["rows"]]
    assert [g["title"] for g in i["groups"]] == re.findall(r'<h3 class="day">([^<]*)</h3>', ipo)
    assert i["note"] in ipo and i["count"] == 11 and i["shown"] == 8
    card = _text(_between(page, 'Highlight</h2>', "</section>"))
    assert card == (f'{hl["event"]} {hl["at"]} · {hl["dots"]} Forecast {hl["forecast"]} Previous {hl["prev"]} {hl["text"]}')


def test_the_lanes_open_with_v1s_headlines_in_the_shape_of_the_poll(seeded):
    page, body = report.render_html(NOW), v2_split.answer(NOW)
    for key, lane in body["lanes"].items():
        drawn = _between(page, f'id="heads-{key}"', "</section>")
        assert sorted(re.findall(r'data-hid="([^"]*)"', drawn)) == sorted(r["headline_id"] for r in lane["rows"])
        assert f'{lane["title"]}</h2>' in page and lane["empty"] in page
        assert {r["lane"] for r in lane["rows"]} == {key}
    assert re.findall(r'data-hid="([^"]*)"', _between(page, 'id="heads-market"', "</section>")) == ["m1", "m2"]
    assert body["since"] == max(r["run_at"] for lane in body["lanes"].values() for r in lane["rows"])
    assert f'NEWS_SINCE = {body["since"]!r}' in page and body["limit"] == report.HEADLINE_LIMIT
    stored = {r["headline_id"]: r for r in report.headline_rows(NOW - 86400, NOW)[0]}
    assert body["lanes"]["market"]["rows"][0] == stored["m1"]
    assert body["lanes"]["x"]["rows"][-1]["source"] == "@sample_two, @sample_one", "one contract is one post"


def test_no_actual_value_and_the_missed_calls_and_the_help(seeded):
    body = v2_split.answer(NOW)
    assert '"actual' not in json.dumps(body["calendar"]) + json.dumps(body["highlight"])     # avo, 9 Nov 2026
    assert body["health"] == [news_rows.HEALTH]
    headlines.keep_health("stocks", None, NOW)
    assert v2_split.answer(NOW)["health"] == []
    page = _text(report.render_html(NOW)).replace(" ", "")
    assert body["foot"].replace(" ", "") in page
    assert len(body["help"]) == 8 and all(p.replace(" ", "") in page for p in body["help"][1:])
    assert body["help"][0].endswith("the posts are grouped by stock. The actual value is not shown: forecast and previous value.")
    assert not any("Refresh" in p for p in body["help"])


def test_the_answer_says_when_it_is_no_longer_true(seeded):
    """The screen reads the board again at the release it counts down to, else at midnight in Amsterdam."""
    assert v2_split.answer(NOW)["turns_at"] == v2_split.answer(NOW)["calendar"]["econ"]["next"]["ts"] == NOW + 5400
    assert v2_split._turns_at(None, date(2027, 3, 28)) - v2_split._turns_at(None, date(2027, 3, 27)) == 23 * 3600


def test_an_empty_store_answers_in_v1s_words():
    page, body = _text(report.render_html(NOW)), v2_split.answer(NOW)
    c = body["calendar"]
    for words in (body["updated"], body["no_highlight"], c["econ"]["none_left"], c["econ"]["empty"], c["fda"]["none_left"],
                  c["fda"]["empty"], c["earnings"]["empty"], c["ipo"]["empty"], *(lane["empty"] for lane in body["lanes"].values())):
        assert words and words in page, words
    assert body["highlight"] is None and body["since"] == NOW and body["stamp"] is None
    assert all(lane["fresh_at"] is None and lane["rows"] == [] for lane in body["lanes"].values())


def test_the_routes_answer_and_write_nothing(seeded, monkeypatch):
    from revenuechaser.core import rawstore
    from revenuechaser.rcdata import ops
    client = dashboard.app.test_client()
    monkeypatch.setattr(rawstore, "write_rows", lambda *a, **k: pytest.fail("a read wrote a row"))
    assert set(client.get("/api/news/v2").get_json()) == set(v2_split.answer())
    monkeypatch.setattr(report, "_picker", lambda: [{"ticker": "AAAA", "name": "Example Corp"}])
    dashboard._RENDER_MEMO.pop("module_news_v2_picker", None)
    assert client.get("/api/news/v2/picker").get_json() == {"ok": True, "names": [{"ticker": "AAAA", "name": "Example Corp"}]}
    # The board's stock filter switch is no data file: turning it makes the list anew.
    monkeypatch.setattr(report, "_picker", lambda: [])
    monkeypatch.setattr(ops, "stock_filter_on", lambda board: board == "news")
    assert client.get("/api/news/v2/picker").get_json() == {"ok": True, "names": []}
    dashboard._RENDER_MEMO.pop("module_news_v2_picker", None)


def test_the_sample_of_the_web_and_phone_tests_is_what_the_server_answers(seeded):
    """Written by ``news_rows.web_sample()``; a change of the answer shows here, and the file is written again."""
    assert json.loads(SAMPLE.read_text(encoding="utf-8")) == news_rows.web_sample()
