"""One whole build of a RevenueChaser serving kind on a GitHub runner (avo, 17 Nov 2026: slow one-off rebuilds go to a
runner; the output is a DuckDB file the code would have built on homesrv).

    python runner/scripts/rc_github_rebuild.py KIND [--allow-shrink] [--cut]
        build KIND from the unpacked Parquet with RevenueChaser's own builder; write result.json: the build's checks
        and every table's (row count, checksum)

Runs inside .github/workflows/rc-github-rebuild.yml with RC_MARKET_DIR / RC_MARKET_RAW_DIR pointed at the unpacked input
bundle (home-server bin/rc-github-rebuild send).
It is RevenueChaser's ``base.build_kind_many`` itself, never a copy of its rules:
- RC_BUILD_WHOLE=1 (set by the workflow) makes ``dirty.plan`` build the kind whole and still write its manifest, so
  homesrv's next pass sees the Parquet as already built;
- the live file of KIND is in the bundle, so the swap's shrink guard runs against it exactly as on homesrv;
  ``allow_shrink`` is passed only when the run asks for it with ``--allow-shrink``, and **never** for ``prices``
  (a prices table may never shrink: avo's standing rule). A kind whose own correction drops rows on purpose needs
  it, or the build spends its hours and then fails at the swap: the ownership rebuild of #935 drops the partial
  first 13F quarter, which takes ``sec13f_periods`` from ~53 rows to ~52 and empties 2013-06-30's ``started`` rows
  out of ``sec13f_filer_breaks``, both over ``serving.MAX_SHRINK`` (#1125, avo's word of 19 Nov 2026). The flag
  relaxes only this kind's own and derived tables (``base.shrink_scope``) and still never lets a table empty;
- nothing is fetched: no provider is called and no key is needed.
"""
import json
import sys
import time

from revenuechaser.rcdata import backup, serving
from revenuechaser.rcdata.build import base


# ``--cut``: the kinds whose Parquet is made on the runner before the build, by the dataset whose ``backfill`` cuts
# every stored document (the bundle carries them as edgar_docs/). avo, 1 Dec 2026: the edgartools 6.5.0 recut of
# sec_forms runs on ci-box, its companies spread over RC_SEC_FORMS_WORKERS.
CUT = {"sec_forms": "sec/forms"}
# The one kind whose tables may never be narrowed, whatever a run asks for (avo's standing rule; DECISIONS S18).
NEVER_SHRINK = "prices"
# The kinds never built here, and why: the bundle and the result are a public release.
STAYS_HOME = {"market": "it holds Kalshi odds, and Kalshi's permission keeps its data on the server (#1819)"}


def parse_argv(argv: list[str]) -> tuple[str, bool, bool]:
    """``KIND [--allow-shrink] [--cut]``; anything else exits, so a typo never builds the wrong thing for hours."""
    rest = [a for a in argv if a not in ("--allow-shrink", "--cut")]
    if len(rest) != 1 or rest[0].startswith("-"):
        sys.exit(f"usage: rc_github_rebuild.py KIND [--allow-shrink] [--cut] (got {argv})")
    if "--cut" in argv and rest[0] not in CUT:
        sys.exit(f"--cut is only for {', '.join(CUT)} (got {rest[0]!r})")
    return rest[0], "--allow-shrink" in argv, "--cut" in argv


def main(kind: str, allow_shrink: bool = False, cut: bool = False) -> int:
    if kind in STAYS_HOME:
        sys.exit(f"refused: {kind} is only rebuilt on the server: {STAYS_HOME[kind]}")
    members = base.kind_datasets(kind)
    if not members:
        sys.exit(f"unknown kind {kind!r}")
    if allow_shrink and kind == NEVER_SHRINK:
        sys.exit(f"refused: --allow-shrink is never passed for {NEVER_SHRINK!r} (its tables are never narrowed)")
    # The kind's derived dataset (no provider: prices/serving, ownership/serve, ...) leads, as its own request would.
    lead = next((d for d in members if not tuple(d.providers)), members[0])
    ctx = base.RunContext(run_id=base.new_run_id(), dataset=lead.name, trigger="rc-github-rebuild")
    ctx.as_of = lead.default_as_of()
    ctx.allow_shrink = allow_shrink
    t0 = time.monotonic()
    cut_s = None
    if cut:
        cutter = next(d for d in members if d.name == CUT[kind])
        cctx = base.RunContext(run_id=base.new_run_id(), dataset=cutter.name, trigger="rc-github-rebuild")
        cutter.backfill(cctx, None, ctx.as_of)
        ctx.notes += cctx.notes
        cut_s = round(time.monotonic() - t0)
        print(json.dumps({"cut": cutter.name, "cut_s": cut_s, "notes": cctx.notes}, default=str), flush=True)
    checks = base.build_kind_many(kind, [(lead, ctx)], lead=ctx)
    out = {"kind": kind, "lead": lead.name, "as_of": ctx.as_of.isoformat(), "notes": ctx.notes,
           "build_s": round(time.monotonic() - t0), "cut_s": cut_s, "checks": checks, "allow_shrink": allow_shrink,
           "tables": backup._table_fingerprints(serving.live_path(kind))}
    json.dump(out, open("result.json", "w"), indent=1, default=str)
    print(json.dumps({k: out[k] for k in ("kind", "lead", "as_of", "build_s", "allow_shrink", "notes")},
                     default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(*parse_argv(sys.argv[1:])))
