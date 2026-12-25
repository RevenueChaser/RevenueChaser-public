"""``scripts/rc_github_rebuild.py``: the runner's own entry point (#1125).

The build itself is ``base.build_kind_many``, tested where it lives. What is this script's own is the one decision
it makes: whether the swap's shrink guard is relaxed for the kind it builds. Those are the rules here, with
``build_kind_many`` replaced by a stub, because a real build needs a Parquet tree.
"""
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "rc_github_rebuild.py"


def _load():
    spec = importlib.util.spec_from_file_location("rc_github_rebuild_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def mod(monkeypatch, tmp_path):
    m = _load()
    seen = {}

    def build_kind_many(kind, members, lead=None):
        seen["kind"] = kind
        seen["allow_shrink"] = [c.allow_shrink for _ds, c in members]
        return {"stub": {"ok": True}}

    monkeypatch.setattr(m.base, "build_kind_many", build_kind_many)
    monkeypatch.setattr(m.backup, "_table_fingerprints", lambda path: {"t": (1, "abc")})
    monkeypatch.setattr(m.serving, "live_path", lambda kind: tmp_path / f"{kind}.duckdb")
    monkeypatch.chdir(tmp_path)
    m.seen = seen
    return m


def _result(tmp_path):
    return json.loads((tmp_path / "result.json").read_text())


def test_without_the_flag_the_guard_is_not_relaxed(mod, tmp_path):
    assert mod.main("ownership") == 0
    assert mod.seen["allow_shrink"] == [False]
    assert _result(tmp_path)["allow_shrink"] is False


def test_the_flag_relaxes_the_guard_for_ownership(mod, tmp_path):
    """#935 drops the partial first 13F quarter, so sec13f_periods loses over 1 % of its rows."""
    assert mod.main("ownership", allow_shrink=True) == 0
    assert mod.seen["allow_shrink"] == [True]
    assert _result(tmp_path)["allow_shrink"] is True


def test_prices_never_takes_the_flag(mod):
    """avo's standing rule: prices are never narrowed."""
    with pytest.raises(SystemExit) as e:
        mod.main("prices", allow_shrink=True)
    assert "prices" in str(e.value)
    assert "kind" not in mod.seen, "the build must not start"


def test_prices_still_builds_without_the_flag(mod, tmp_path):
    """The refusal is of the flag, not of the kind: prices builds as before, and says it was not relaxed."""
    assert mod.main("prices") == 0
    assert mod.seen["allow_shrink"] == [False]
    assert _result(tmp_path)["allow_shrink"] is False


def test_the_cli_reads_the_flag(mod):
    assert mod.parse_argv(["ownership"]) == ("ownership", False, False)
    assert mod.parse_argv(["ownership", "--allow-shrink"]) == ("ownership", True, False)
    assert mod.parse_argv(["sec_forms", "--cut"]) == ("sec_forms", False, True)
    with pytest.raises(SystemExit):
        mod.parse_argv(["ownership", "--cut"])        # only a kind that cuts stored documents takes it
    with pytest.raises(SystemExit):
        mod.parse_argv(["ownership", "--whatever"])
    with pytest.raises(SystemExit):
        mod.parse_argv([])


def test_cut_makes_the_parquet_before_the_build(mod, tmp_path, monkeypatch):
    """sec_forms on ci-box (avo, 1 Dec 2026): every stored document is cut first, then the kind is built."""
    order = []
    forms = next(d for d in mod.base.kind_datasets("sec_forms") if d.name == "sec/forms")
    monkeypatch.setattr(type(forms), "backfill",
                        lambda self, ctx, start, end: (order.append(("cut", start)), ctx.notes.append("cut 2"))[0])
    built = mod.base.build_kind_many
    monkeypatch.setattr(mod.base, "build_kind_many", lambda *a, **kw: (order.append(("build", None)), built(*a, **kw))[1])
    assert mod.main("sec_forms", cut=True) == 0
    assert order == [("cut", None), ("build", None)]
    out = _result(tmp_path)
    assert "cut 2" in out["notes"] and out["cut_s"] is not None


def test_without_cut_nothing_is_cut(mod, tmp_path, monkeypatch):
    forms = next(d for d in mod.base.kind_datasets("sec_forms") if d.name == "sec/forms")
    monkeypatch.setattr(type(forms), "backfill", lambda *a: pytest.fail("cut without --cut"))
    assert mod.main("sec_forms") == 0
    assert _result(tmp_path)["cut_s"] is None


def test_the_market_store_is_never_built_here(mod, tmp_path):
    """It holds Kalshi odds, whose permission keeps the data on the server; a result here is a public release (#1819)."""
    with pytest.raises(SystemExit) as e:
        mod.main("market")
    assert "only rebuilt on the server" in str(e.value)
    assert "kind" not in mod.seen and not (tmp_path / "result.json").exists()
    workflow = (SCRIPT.parents[1] / ".github" / "workflows" / "rc-github-rebuild.yml").read_text(encoding="utf-8")
    offered = next(line for line in workflow.splitlines() if line.strip().startswith("options: ["))
    assert "prices" in offered and "market" not in offered
