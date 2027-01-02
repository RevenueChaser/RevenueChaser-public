"""What v2's SPX Gamma screens read (``/api/spxgamma/v2``): v1's page of a stored day, every sentence and number in v1's words
and order, and no file."""
from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from revenuechaser.app import dashboard
from revenuechaser.module_spx_gamma import chain_day, render, run, store, store_reads, v2_split
from revenuechaser.module_spx_gamma.charts import position_map, tornado

from . import spx_rows as rows
from .conftest import make_candles, store_day

SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "spxgamma" / "spxgamma.sample.json"
#: What the page's words do not include: fields the screen reads and never prints, and the charts' numbers.
SILENT = {"kind", "tone", "id", "day", "built_from", "newest", "from_chain", "fold", "on", "ok"}
CHARTS = {"week", "map", "tornado", "cumulative"}


@pytest.fixture
def served(monkeypatch):
    dashboard._SPXGAMMA_MEMO.clear()
    monkeypatch.setattr(dashboard, "_memo_render", lambda name, key, render: render())
    with rows.served() as kept:
        yield kept
    dashboard._SPXGAMMA_MEMO.clear()


def _get(query: str = "", status: int = 200, **headers) -> dict:
    r = dashboard.app.test_client().get("/api/spxgamma/v2" + query, headers=headers)
    assert r.status_code == status
    return r.get_json()


def _v1_texts(snapshot: dict, prev: dict | None) -> list[str]:
    """v1's page of the day, text by text, without its drawings, its help (v2's says what v2's REFRESH does) and the
    drawing in letters of the flip scale (v2 sends its rows)."""
    page = render.render_html(snapshot, prev_snapshot=prev, tornado_html="<i></i>").split("<body>")[1]
    page = page.replace(str(render.HELP), "")
    page = re.sub(r"(?s)<(style|script|title|svg|pre)\b.*?</\1>|<!--.*?-->", "", page)
    return [t for t in (html.unescape(x).strip() for x in re.split(r"<[^>]+>", page)) if t and t != "→"]


def _words(part) -> str:
    if isinstance(part, dict):
        return "" if part.get("kind") in CHARTS else "".join(_words(v) for k, v in part.items() if k not in SILENT)
    return "".join(map(_words, part)) if isinstance(part, list) else str(part)


def _tight(text: str) -> str:
    return re.sub(r"[\s·]", "", text)


def _blocks(body, kind: str) -> list[dict]:
    if isinstance(body, dict):
        return ([body] if body.get("kind") == kind else []) + [b for v in body.values() for b in _blocks(v, kind)]
    return [b for v in body for b in _blocks(v, kind)] if isinstance(body, list) else []


@pytest.mark.parametrize("name", list(rows.DAYS))
def test_every_text_of_v1s_page_stands_in_v1s_order(served, name):
    day = rows.DAYS[name][0]
    body = v2_split.answer(day)             # the route's JSON sorts its keys, so the order is read before it
    assert _get(f"?day={day}") == body
    said, at = _tight(_words(body)), 0
    texts = _v1_texts(served[day], run._load_prev_snapshot(None, day, run.day_source(served[day])))
    assert len(texts) > 600
    if body["from_chain"]:                  # v2 has a figure of its own in three of these tiles (#3264)
        texts = texts[:texts.index("IV30")] + texts[texts.index("Put/call volume"):]
    for text in texts:
        found = said.find(_tight(text), at)
        assert found >= 0, f"v1 prints {text!r} here"
        at = found + len(_tight(text))


def test_a_day_of_the_chain_has_a_figure_in_every_tile(served):
    """#3264: three of the eight read "n/a" there. The chain holds no quotes, so the move comes from its volatility."""
    snapshot, body = served[rows.CHAIN_DAY.isoformat()], _get(f"?day={rows.CHAIN_DAY}")
    tiles = [t for b in _blocks(body, "tiles") for t in b["tiles"]]
    assert not [t["label"] for t in tiles if t["value"].startswith("n/a")]
    said = {t["label"]: (t["value"], t["note"], t["tone"]) for t in tiles}
    assert said["Expected move"] == (f"±{snapshot['expected_move']['points']:,.1f}", "one session, from IV", "")
    assert said["IV30"] == ("21.0%", "at the money, from the chain", "")
    assert said["Expires tonight"] == ("+350.0K", "2026-12-11, 50% of net gamma", "pos")
    assert not {"Straddle", "Net premium"} & set(said), "no figure stands under a name it is not"
    # A day of Unusual Whales keeps its own figures, and a figure from a later session its "n/a (historical)".
    kept = {name: [t["label"] for b in _blocks(_get(f"?day={rows.DAYS[name][0]}"), "tiles") for t in b["tiles"]] for name in ("uw", "later")}
    assert all({"Straddle", "Net premium"} <= set(labels) for labels in kept.values())


def test_the_levels_are_sent_with_the_prices_they_stand_at(served):
    """#3265: the screens put them in price order with spot among them, so each has its number beside v1's words."""
    for name, (day, _) in rows.DAYS.items():
        snapshot, (line,) = served[day], _blocks(_get(f"?day={day}"), "levels")
        levels = snapshot["levels"]
        assert [r["label"] for r in line["rows"]] == ["HVL (flip)", "Call wall", "Put wall", "Magnet"]
        assert [r["at"] for r in line["rows"]] == [levels[k] for k in ("gamma_flip_all", "upper_resistance_band", "lower_support_band", "equilibrium_point")]
        assert all(r["value"] == render.fmt_level(r["at"]) for r in line["rows"]), name
        assert (line["spot"], line["flip"]) == (snapshot["current_level"], levels["gamma_flip_all"])


def test_a_level_the_day_has_not_is_sent_without_a_price(served):
    snapshot = served[rows.DAY]
    snapshot["levels"] = {**snapshot["levels"], "lower_support_band": None}
    line, = _blocks(_get(), "levels")
    assert [r["label"] for r in line["rows"] if r["at"] is None] == ["Put wall"]


def test_the_bars_by_expiry_add_up_to_the_net_gamma_and_the_next_one_is_marked(served):
    snapshot, body = served[rows.CHAIN_DAY.isoformat()], _get(f"?day={rows.CHAIN_DAY}")
    bars, = _blocks(body, "expiries")
    assert sum(r["value"] for r in bars["rows"]) == pytest.approx(snapshot["net_gamma_total"])
    assert bars["total"] == render.fmt_signed_compact(snapshot["net_gamma_total"]) == _blocks(body, "pairs")[0]["rows"][1]["v"]
    assert [(r["name"], r["mark"]) for r in bars["rows"]] == [("2026-12-11", "gone tonight"), ("2027-01-15", "")]
    # Unusual Whales summed the strikes and the expiries on its own, so a day of theirs can say two sums.
    assert "the source's own sum over the expiries differs" in json.dumps(_get()["groups"]) and "sum over the expiries differs" not in json.dumps(body)


def test_the_later_expiries_are_one_bar_and_a_settled_one_is_none():
    days = ["2026-12-10"] + [f"2026-12-{d}" for d in range(11, 31)]
    live = [{"expiry": d, "dte": float(i), "net_gex": 10.0 * i - 45.0} for i, d in enumerate(days)]
    total = sum(r["net_gex"] for r in live[1:])
    snapshot = {**rows.chain_snapshot(), "expiry_distribution": live, "net_gamma_total": total,
                "front_expiry_share": {"expiry": "2026-12-11", "front_net_gex": -35.0, "total_net_gex": total, "share_pct": 0.0}}
    bars = v2_split._expiry_group(snapshot, {})["blocks"][0]["rows"]
    assert len(bars) == v2_split.EXPIRIES + 1 and (bars[0]["name"], bars[-1]["name"]) == ("2026-12-11", "Later (9)")
    assert sum(r["value"] for r in bars) == pytest.approx(total)
    assert v2_split._expiry_group({"front_expiry_share": None}, {}) is None


def _grid(monkeypatch, book: list[dict], spot: float = 6803.0) -> tuple[list[dict], dict, dict[str, dict]]:
    """The group's blocks for an invented ``book``, the grid among them, and its rows by their strike."""
    monkeypatch.setattr(chain_day, "chain", lambda session: book if session == rows.CHAIN_DAY else [])
    blocks = v2_split._grid_group({"asof_date": rows.CHAIN_DAY.isoformat(), "current_level": spot}, {"from_chain": True})["blocks"]
    grid, = _blocks(blocks, "grid")
    return blocks, grid, {r["strike"]: r for r in grid["rows"]}


def test_the_strikes_by_expiry_add_up_to_the_bars_by_expiry(served):
    """#3546: what lies outside the strikes shown has rows of its own, so nothing of an expiry is left out."""
    body = _get(f"?day={rows.CHAIN_DAY}")
    grid, = _blocks(body, "grid")
    bars, = _blocks(body, "expiries")
    assert [c["name"] for c in grid["columns"]] == [*(r["name"] for r in bars["rows"]), "All expiries"]
    assert grid["totals"] == [*(r["text"] for r in bars["rows"]), bars["total"]]
    assert all(len(r["cells"]) == len(grid["columns"]) for r in grid["rows"])
    assert [r["strike"] for r in grid["rows"] if r["outside"]] == ["Over 7,000", "Under 6,600"]


def test_the_grid_rounds_strikes_to_a_row_and_keeps_the_later_expiries_in_one_column(monkeypatch):
    days = [rows.CHAIN_DAY + timedelta(days=n) for n in range(11)]          # today's own has settled: ten are live
    book = [rows._row(d, k, call, put) for d in days for k, call, put in
            ((6790.0, 10, 0), (6800.0, 20, 0), (6810.0, 30, 0), (6815.0, 0, 50), (7100.0, 7, 0), (6000.0, 0, 9))]
    _, grid, by = _grid(monkeypatch, book)
    assert [(c["name"], c["note"]) for c in grid["columns"]][-3:] == [("2026-12-18", "8d"), ("Later (2)", ""), ("All expiries", "")]
    assert len(grid["columns"]) == v2_split.GRID_EXPIRIES + 2
    assert list(by) == ["Over 7,000", "6,825", "6,800", "Under 6,600"] and (grid["spot"], grid["spot_at"]) == ("Spot 6,803", 2)
    assert [c["t"] for c in by["6,800"]["cells"]][-3:] == ["+120.0K", "+240.0K", "+1.2M"]
    assert [c["t"] for c in by["6,825"]["cells"]][-3:] == ["-100.0K", "-200.0K", "-1.0M"]
    assert grid["totals"][-3:] == ["+16.0K", "+32.0K", "+160.0K"]


def test_the_tint_follows_the_largest_figure_shown_and_each_column_has_its_largest_marked(monkeypatch):
    near, far = (rows.CHAIN_DAY + timedelta(days=n) for n in (1, 8))
    book = [rows._row(near, 6800.0, 400, 0), rows._row(near, 6700.0, 0, 110), rows._row(near, 6750.0, 1, 0), rows._row(far, 6700.0, 0, 90),
            rows._row(near, 7500.0, 9000, 0),                               # past the window: it sets no tint
            {**rows._row(far, 6800.0, 5, 5), "call_gex": None, "put_gex": None}]
    blocks, _, by = _grid(monkeypatch, book)
    assert [c["step"] for c in by["6,800"]["cells"]] == [4, 0, 0] and by["6,800"]["cells"][1]["t"] == "—", "no greeks is no zero"
    assert [c["step"] for c in by["6,700"]["cells"]] == [-2, -1, 0] and by["6,750"]["cells"][0]["step"] == 0
    assert [[c["lead"] for c in by[k]["cells"]] for k in ("6,800", "6,700", "Over 7,000")] == [[True, False, True], [False, True, False], [False] * 3]
    assert [(r["k"], r["v"], r["tone"], r["more"]) for r in _blocks(blocks, "pairs")[0]["rows"]] == [
        ("Largest positive", "+800.0K", "pos", f" · 6,800 · {near}"), ("Largest negative", "-220.0K", "neg", f" · 6,700 · {near}")]
    # A book of one sign has no largest of the other.
    assert [r["k"] for r in _blocks(_grid(monkeypatch, book[:1])[0], "pairs")[0]["rows"]] == ["Largest positive"]


def test_a_day_without_a_stored_chain_says_so(served, monkeypatch):
    said = {name: next(g for g in _get(f"?day={day}")["groups"] if g["id"] == "g5c")["blocks"] for name, (day, _) in rows.DAYS.items() if name != "chain"}
    assert [[b["text"] for b in blocks] for blocks in said.values()] == [["No option chain by strike and expiry is stored for this day."]] * 2
    monkeypatch.setattr(chain_day, "chain", lambda session: [])
    assert not _blocks(_get(f"?day={rows.CHAIN_DAY}"), "grid")


@pytest.mark.parametrize(("dollars", "up", "down"), [(2.5e9, "sell $2.5B", "buy $2.5B"), (-2.5e9, "buy $2.5B", "sell $2.5B")])
def test_dealers_hedge_against_the_move_when_gamma_is_positive_and_with_it_when_not(dollars, up, down):
    table = v2_split._hedge({"current_level": 6800.0, "strike_exposures": [{"dollar_gamma_oi": dollars * 2}, {"dollar_gamma_oi": -dollars}, {"dollar_gamma_oi": None}]})
    assert table["rows"] == [["+1% to 6,868", up], ["−1% to 6,732", down]]
    assert "dealers are long the calls and short the puts" in table["note"]
    assert v2_split._hedge({"current_level": 6800.0, "strike_exposures": []})["kind"] == "note"


@pytest.mark.parametrize(("front", "label", "note"), [
    ({"dte": 1.0, "share_pct": 50.0}, "Expires tonight", "2026-12-11, 50% of net gamma"),
    ({"dte": 3.0, "share_pct": 50.0}, "Expires next", "2026-12-11, 50% of net gamma"),        # a Friday's chain: Monday is next
    ({"dte": 1.0, "share_pct": -40.0}, "Expires tonight", "2026-12-11, all expiries +700.0K"),    # the two have opposite signs: no share
])
def test_what_expires_next_is_called_tonight_only_when_it_is(front, label, note):
    snapshot = {**rows.chain_snapshot()}
    snapshot["expiry_distribution"] = [{**r, "dte": front["dte"]} if r["expiry"] == "2026-12-11" else r for r in snapshot["expiry_distribution"]]
    snapshot["front_expiry_share"] = {**snapshot["front_expiry_share"], "share_pct": front["share_pct"]}
    tile = v2_split._chain_tiles(snapshot, {"front_share": render._front_share(snapshot)})["Net premium"]
    assert (tile["label"], tile["note"]) == (label, note)


def test_the_30_day_volatility_is_between_the_two_expiries_around_it():
    terms = [{"dte": 1.0, "volatility": 0.9}, {"dte": 20.0, "volatility": 0.10}, {"dte": 40.0, "volatility": 0.20}]
    assert v2_split._iv30({"vol_term": terms}) == pytest.approx(((0.5 * 0.01 * 20 + 0.5 * 0.04 * 40) / 30) ** 0.5)
    assert v2_split._iv30({"vol_term": terms[:1]}) is None, "tomorrow's expiry is no 30-day figure"


def test_the_flip_scale_and_the_help_say_what_v1s_say(served):
    body = _get()
    drawn = render.render_html(served[rows.DAY]).split("<pre")[1]
    for row in _blocks(body, "scale")[0]["rows"]:
        for text in row:
            assert text in html.unescape(drawn)
    assert body["help"][0] in " ".join(html.unescape(re.sub(r"<[^>]+>", "", str(render.HELP))).split())
    # v2 says its own two presses in place of v1's closing lines on them
    assert len(body["help"]) == 2 and "Fetch" not in body["help"][0]
    assert "Fetch builds one picked day" in body["help"][1] and "REFRESH builds the open day again" in body["help"][1]


@pytest.mark.parametrize("name", list(rows.DAYS))
def test_the_charts_hold_v1s_figures(served, name):
    day = rows.DAYS[name][0]
    snapshot, body = served[day], _get(f"?day={day}")
    fig = position_map.build(snapshot, include_tornado=False)
    level_map, = _blocks(body, "map")
    assert level_map["closes"] == list(fig.data[0].y) and level_map["dates"] == list(fig.data[0].x)
    assert [level_map["lo"], level_map["hi"]] == list(fig.layout.yaxis.range)
    printed = " ".join(a.text for a in fig.layout.annotations)
    assert level_map["levels"] and all(f"<b>{x['label']}</b>" in printed for x in level_map["levels"])
    # every filled box of v1's map is a zone here, and the regime zones stand first
    assert len(level_map["zones"]) == sum(s.type == "rect" for s in fig.layout.shapes)
    bars, = _blocks(body, "tornado")
    strikes = tornado.tornado_rows(snapshot)
    assert bars["values"] == [r["net_gamma"] for r in strikes] and bars["range"] == tornado.tornado_range(strikes)[1]
    env, = _blocks(body, "cumulative")
    line = position_map.build_envelope_fig(snapshot).data[0]
    assert (env["strikes"], env["values"]) == (list(line.x), list(line.y))
    week = render.build_context(snapshot, None, data_root=run.DATA_ROOT)["week_chart"]
    drawn = _blocks(body, "week")
    assert [b["title"] for d in drawn for b in d["bars"]] == [b["title"] for b in (week or {"bars": []})["bars"]]


def test_no_edge_of_a_drawing_is_called_a_level(served):
    """#3065: the map's legend gave the axis ends as the ends of a zone, and a band ended at the sum's own window."""
    for day in (rows.DAY, rows.CHAIN_DAY.isoformat()):
        body = _get(f"?day={day}")
        (level_map,), (env,) = _blocks(body, "map"), _blocks(body, "cumulative")
        flip = f"{level_map['zones'][0]['lo']:,.0f}"
        assert [z["said"] for z in level_map["zones"][:2]] == [f"above {flip}", f"below {flip}"]
        assert not {x["value"] for x in env["levels"] if x["label"] != "Zero crossing"} & {env["strikes"][0], env["strikes"][-1]}
        page = json.dumps(body, ensure_ascii=False)
        assert "of the window of 5 % around the index, not a level" in page
        assert "Zero crossing within 5 % of the index:" in page and "approx. gamma flip" not in page


def test_the_tables_write_numbers_not_raw_values(served):
    """#3065: options volume read "1878948.0", the premium "None", days to expiry "4.0", the open interest "2648405.0"."""
    uw, chain = (json.dumps(_get(f"?day={d}")["groups"], ensure_ascii=False) for d in (rows.DAY, rows.CHAIN_DAY.isoformat()))
    assert all(t in uw for t in ('"1,200,500 / 1,500,300"', '"-15,000,000"', "Open interest 2,100,400", '"Weekly Δ long"'))
    assert chain.count('"n/a (not in the ThetaData chain)"') == 2
    for page in (uw, chain):
        assert not re.search(r'"(None|\d+\.0)"', page)


def test_a_bar_past_the_cap_is_marked_as_v1_marks_it(served):
    bars, = _blocks(_get(), "tornado")
    past = [t for v, t in zip(bars["values"], bars["texts"]) if abs(v) > bars["range"] / 1.15]
    assert past and all(t[0] in "▸◂" for t in past)


def test_the_panels_v1_closes_are_folds_and_the_others_are_not(served):
    groups = _get()["groups"]
    assert [g["id"] for g in groups] == ["g1", "g2", "g3", "g4", "g5", "g5b", "g5c", "g6", "g6b", "g7", "g8", "g9", "g10", "g11"]
    assert [g["fold"] for g in groups] == [False] * 8 + [True] * 6


def test_what_v1_never_reaches_is_not_moved(served, monkeypatch):
    """Dead in v1: the "Recorded sessions" block, the still picture of the map, the map with the tornado beside it, and
    candles, as the stored closes carry no open."""
    drawn = []
    whole = position_map.build
    monkeypatch.setattr(position_map, "build", lambda s, include_tornado=True: drawn.append(include_tornado) or whole(s, include_tornado=include_tornado))
    for day, snapshot in served.items():
        page = render.render_html(snapshot, chart_html="<i></i>", chart_png="map.png")
        assert "Recorded sessions" not in page and "map.png" not in page
        assert _blocks(_get(f"?day={day}"), "map")
    assert drawn == [False] * len(served)
    # The stored closes have no open, and a Fetch's own candle file gives way to them.
    old = {"ohlc": {"source": "yfinance", "data": make_candles()}}
    assert run.with_store_inputs(old, rows.DAY)["ohlc"] == {**store_reads.read_day(rows.DAY)["ohlc"]} != old["ohlc"]


@pytest.fixture
def stored(monkeypatch, tmp_path):
    """One day of the ThetaData chain in the board's own store, as the nightly run leaves it, and an empty cache folder."""
    day = rows.CHAIN_DAY.isoformat()
    monkeypatch.setattr(run, "DATA_ROOT", tmp_path / "cache")
    monkeypatch.setattr(chain_day, "chain", lambda session: rows.chain_rows())
    monkeypatch.setattr(chain_day, "previous_rows", lambda session: [])
    store_day(day, chain_day.manifest(rows.CHAIN_DAY, day, 6800.0, None))
    dashboard._SPXGAMMA_MEMO.clear()
    yield day
    dashboard._SPXGAMMA_MEMO.clear()


def _files(*roots: Path) -> dict[str, str]:
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for root in roots for p in sorted(root.rglob("*")) if p.is_file()}


def test_a_day_without_its_snapshot_is_built_from_the_store_and_nothing_is_written(stored, tmp_path):
    before = _files(tmp_path)
    built = _get()
    assert (built["day"], built["newest"], built["built_from"]) == (stored, stored, v2_split.REBUILT)
    assert _get("?rebuild=1") == built and _files(tmp_path) == before

    run.refresh(stored)                     # v1's own Refresh writes the snapshot its page is drawn from
    kept = _files(tmp_path)
    asked = _get()
    assert asked["built_from"] == v2_split.STORED
    assert {**asked, "built_from": ""} == {**built, "built_from": ""}
    assert _files(tmp_path) == kept


def test_only_the_newest_day_is_read_from_its_file_and_a_file_this_code_cannot_read_is_built_again(stored, monkeypatch):
    run.refresh(stored)
    whole = v2_split._stored_snapshot
    monkeypatch.setattr(v2_split, "_stored_snapshot", lambda day: {"asof_date": day, "levels": []})
    assert _get()["built_from"] == v2_split.REBUILT
    monkeypatch.setattr(v2_split, "_stored_snapshot", whole)
    dashboard._SPXGAMMA_MEMO.clear()
    assert _get()["built_from"] == v2_split.STORED
    monkeypatch.setattr(v2_split, "newest", lambda: "2026-12-11")       # v1 builds a past day again when it is opened
    dashboard._SPXGAMMA_MEMO.clear()
    assert _get(f"?day={stored}")["built_from"] == v2_split.REBUILT


def test_a_stored_day_whose_chain_is_gone_says_so(stored, monkeypatch):
    monkeypatch.setattr(chain_day, "chain", lambda session: [])
    assert stored in _get(f"?day={stored}", 404)["error"]


def test_a_day_is_built_once_while_its_files_stand_and_again_on_refresh(served, monkeypatch):
    built, whole = [], v2_split.answer
    monkeypatch.setattr(v2_split, "answer", lambda day=None, rebuild=False: built.append((day, rebuild)) or whole(day, False))
    monkeypatch.setattr(dashboard, "_data_version", lambda: ("a",))
    _get(), _get(f"?day={rows.DAY}")
    assert built == [(rows.DAY, False)]
    _get("?rebuild=1"), _get()
    assert built[1:] == [(rows.DAY, True)], "the pressed answer is not kept in place of the plain one"
    monkeypatch.setattr(v2_split, "stamp", lambda day: (1, 2))       # v1's Refresh wrote the snapshot again
    _get()
    monkeypatch.setattr(dashboard, "_data_version", lambda: ("b",))
    _get()
    assert len(built) == 4


def test_a_bad_day_another_site_and_a_day_that_is_not_stored_are_refused(served):
    for bad in ("2026-8-14", "../x", "2026-08-14x", "2026-02-30", "20260814"):
        _get(f"?day={bad}", 400)
    _get("?day=2026-08-15", 404)
    for path in ("", "/days"):
        assert _get(path, 403, **{"Sec-Fetch-Site": "cross-site"})["ok"] is False


def test_an_empty_store_says_so(monkeypatch):
    monkeypatch.setattr(store, "latest", lambda: None)
    monkeypatch.setattr(store, "latest_day", lambda: None)
    assert _get() == {"ok": True, "day": None, "message": v2_split.EMPTY}


def test_the_calendar_is_v1s_and_says_which_days_can_be_opened(served):
    got = {d["day"]: d for d in v2_split.days(rows.CHAIN_DAY)["days"]}
    assert len(got) == 34 and all(d["weekday"] < 5 for d in got.values())
    got = {d["day"]: d for d in json.loads(SAMPLE.read_text(encoding="utf-8"))["days"]["days"]}
    assert (got["2026-07-31"]["tone"], got[rows.PREV]["tone"], got[rows.DAY]["tone"]) == ("neg", "pos", "")
    assert got["2026-07-31"]["title"] == "2026-07-31 · Net GEX -1200 · Short Gamma"
    assert [d for d, r in got.items() if r["stored"]] == [rows.PREV, rows.DAY]
    r = dashboard.app.test_client().get("/api/spxgamma/v2/days")
    assert r.status_code == 200 and r.get_json()["ok"] is True


def test_v1s_pin_state_has_no_source_on_a_chain_day(served):
    """v1's header says Breakdown, Pin Zone or Acceleration from UW's volume walls. A ThetaData day has none, so v1
    hides the badge, and v2 has no chip for it (SH8b)."""
    shell = (Path(dashboard.__file__).resolve().parents[1] / "templates" / "dashboard.html").read_text(encoding="utf-8")
    assert "spx.hidden = (pv == null || cw == null || spot == null);" in shell
    walls = {name: [served[day]["levels"].get(k) for k in ("put_wall_vol", "call_wall_vol")]
             for name, (day, _) in rows.DAYS.items()}
    assert None not in walls["uw"] and walls["chain"] == [None, None]
    assert not [c for c in _get(f"?day={rows.DAYS['chain'][0]}")["chips"] if c["t"].startswith("SPX:")]


def test_the_sample_of_the_screens_is_what_the_routes_answer():
    assert SAMPLE.read_text(encoding="utf-8") == rows.sample_text(), "write spx_rows.sample_text() to the file"
