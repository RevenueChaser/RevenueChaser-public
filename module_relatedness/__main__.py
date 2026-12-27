"""CLI for the Relatedness board. The board itself calls no model since #1520: its profiles are the SEC reading
service's answers. Only theme naming (``--name-themes``, ``--rebuild-themes --name``) calls one, through its own
Settings pair (job ``relatedness.naming``).

    python -m revenuechaser.module_relatedness --run [--limit N] [--cap USD] [--floor M | --tickers A,B]
    python -m revenuechaser.module_relatedness --score [--force]
    python -m revenuechaser.module_relatedness --status
    python -m revenuechaser.module_relatedness --name-themes [--run-id ID]
    python -m revenuechaser.module_relatedness --rebuild-themes [--run-id ID] [--name | --build-only]
        [--floor M | --tickers A,B] [--nmf-init INIT] [--nmf-max-iter N] [--coarse {nmf,sector}]
    python -m revenuechaser.module_relatedness --cutover --run-id ID
        [--adopt-medium-from ID] [--coarse {nmf,sector}]
    python -m revenuechaser.module_relatedness --compare-themes A,B
    python -m revenuechaser.module_relatedness --backfill-member-ranks [--run-id ID]

``--method embedding`` (avo, 16 Nov 2026) builds the fine themes from the companies' stored vectors (k-means)
instead of the tag NMF; everything after the fine cut is shared. ``--compare-themes A,B`` prints two runs side by
side (theme counts per level, adjusted Rand index over the companies both theme) and writes nothing.
``--adopt-medium-from current`` adopts the live run's medium names, which is what the monthly run does (decision D:
an unchanged theme keeps its name). A run that leaves more than ``MAX_UNTHEMED`` of its companies unthemed is not
cut over; the live run stays.

``--backfill-member-ranks`` (#2367) fills the NULL ``relatedness_theme_members.rank`` of the current (or ``--run-id``)
run from today's caps, the order the naming prompt takes its example companies in; store-only, no model call. A
cutover fills them itself.

``--coarse sector`` (#108) builds the coarse level from the 11 Morningstar sectors instead of the agglomerative cut;
once the live run is a sector run, every later --rebuild-themes / --cutover must pass it too (the default is nmf).

``--score`` is the scoring step (#884), run by hand: its Saturday timer went on 27 Dec 2026, because the weekly Sunday
Fetch scores every pair and saves the same tables. It rescores only when
the SEC reading service answered something new since the saved payload (avo, 20 Nov 2026). It scores every
pair of the **stored** profiles, so it calls no writer, downloads nothing and costs nothing, and it takes no
selection, no ``--cap`` and no ``--limit``. Unlike a Refresh it writes: the company vectors it embeds are cached
and the peers go to ``relatedness_scores``. A run whose profiles are all older than the saved payload is skipped
and says so; ``--force`` scores anyway. It holds the board's job lock, so beside a Fetch it writes nothing and
exits 3.

Theme naming (``--name-themes``) is gated by its writer's off-peak window and stops cleanly at peak, keeping the
names already written; EVREN's naming run is not gated at all. ``--cutover`` is store-only (no LLM) and takes a shadow
run id: the current (live) run is refused, so build a new one with
``--rebuild-themes``. ``--rebuild-themes`` refuses the current run id too.

``--floor`` (USD millions) and ``--tickers`` choose the names (#108 S0): the names ``--run`` profiles, and the
universe ``--rebuild-themes`` fits. Without either, ``--run`` profiles the whole classification universe and the fit
covers it, as before. They go with ``--run`` and ``--rebuild-themes`` only; ``--status``, ``--name-themes`` and
``--cutover`` refuse them. WARNING: ``--run`` with a selection is a full Fetch of exactly those names. It downloads
their missing filings from SEC, reads the SEC reading service's profiles, and replaces the board:
all peer scores, ``relatedness_latest.json`` and a result-history run then cover only the selection until the next
default run. Run it only with the user's typed words, never under the standing permission.
``--rebuild-themes --build-only`` writes the shadow run and stops: no cutover, no naming; name
it with ``--name-themes --run-id ID`` and switch with ``--cutover --run-id ID``.
``--nmf-init`` and ``--nmf-max-iter`` set the NMF fit of a ``--rebuild-themes`` run (default ``themes.DEFAULT_FIT``,
nndsvda / 500 since #108 S1); the summary names the fit used, as ``theme_runs`` has no column for it.
``--k-medium N`` sets that run's medium theme cut; without it the engine derives ``max(2, n_fine // 2)`` from the
realised fine count, which is the live default and what #57 asks to compare. The value is still clamped below
``n_fine``, so the summary names both: ``k_medium_requested`` (``"default"`` when the flag is absent) beside the
realised ``k_fine`` and ``k_medium``. A sweep is therefore three ``--rebuild-themes --build-only --k-medium N``
runs, which make no provider call and no cutover.

``--provider``, ``--limit`` and ``--cap`` are still accepted with ``--run`` (the dashboard and RC-Relatedness-OffPeak
pass them) but reach no model: the board's writer went with #1520 (#2257 F7). ``--provider`` still picks the ``--run``
path, and on the DeepSeek path ``--limit N`` keeps only the first N names, so the payload then covers only them.
The writer's key is the SEC reading service's concern, so ``--run`` no longer stops on a missing one (#2257 F6). ``--provider`` does not go with theme
naming, which runs on its own Settings pair (#2257 F4).

``--run`` here is a writer process of its own, so it opens the board file: beside another RevenueChaser process it
waits ~29 s (``core.rawstore.brief_wait``) and then raises ``StoreLockedError``. That is what ended the weekly
run of 21 Nov 2026 (#1255), so RC-Relatedness-OffPeak no longer uses this path: it runs
``scripts.board_fetch relatedness``, which waits for the store to be idle and asks the dashboard -- the one
writer -- for the same whole-board Fetch, with the 10 USD cap. Use ``--run`` by hand only when the dashboard is
not running.
"""
from __future__ import annotations

import argparse
import json
import time

from revenuechaser.core import llm_writers as writers, offpeak
from revenuechaser.core.providers import deepseek, evren

from . import engine
from . import settings as rel_settings


def _summary(**kwargs) -> str:
    fields = ("provider", "run_id", "named", "copied", "pending", "next_off_peak", "stopped_reason",
              "themes", "rows", "adopted", "fines_reparented", "dropped_mediums", "profiled",
              "unthemed", "out_of_universe", "fit", "k_fine", "k_medium", "k_medium_requested", "coarse",
              "k_coarse", "error")
    return json.dumps({k: kwargs.get(k) for k in fields
                       if k in kwargs}, ensure_ascii=False)


def _free_run(provider: str, chosen, limit: int | None, model: str | None = None) -> int:
    """``--run`` with EVREN (#360): the summary names the provider, the model and the calls (0 USD
    each). ``limit`` caps the calls; none by default (avo, 2 Nov 2026)."""
    from revenuechaser.core import llm_writers
    mod = llm_writers.client(provider)
    before = mod.calls()
    try:
        payload = engine.run(tickers=chosen, provider=provider, max_calls=limit, **_model_kw(model))
    except engine.AlreadyRunning as exc:
        print(json.dumps({"skipped": str(exc)}, ensure_ascii=False))
        return 1
    reason = payload.get("stopped_reason")
    out = {"provider": provider, "model": model or mod.MODEL, "calls": mod.calls() - before,
           "cost_usd": mod.COST_USD_PER_CALL * (mod.calls() - before),
           "done": payload.get("n"), "pending": payload.get("pending") or 0,
           "stale": sum(1 for c in payload.get("companies") or [] if c.get("stale"))}
    if reason:
        out["stopped_reason"] = reason
    if payload.get("error"):
        out["error"] = payload["error"]
    print(json.dumps(out, ensure_ascii=False))
    return 0


def _floor(value: str) -> float:
    """A market-cap floor in USD millions; above 0 (the universe at 0 would also keep the names with no cap)."""
    floor = float(value)
    if not floor > 0:
        raise argparse.ArgumentTypeError("--floor is USD millions and must be above 0")
    return floor


def _max_iter(value: str) -> int:
    """NMF iterations: a whole number, at least 1."""
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("--nmf-max-iter must be at least 1")
    return n


def _k_medium(value: str) -> int:
    """The medium cut: a whole number, at least 1. The engine still clamps it below the realised fine count."""
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("--k-medium must be at least 1")
    return n


def _selection(args) -> list[str] | None:
    """The names ``--floor`` or ``--tickers`` choose; None keeps the default (the universe, no cap floor)."""
    if args.tickers:
        return [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    if args.floor is not None:
        from revenuechaser.core.universe import BOARD_OPERATING_ONLY, classification_universe
        return classification_universe(args.floor * 1_000_000,
                                       operating_only=BOARD_OPERATING_ONLY["module_relatedness"],
                                       board="relatedness")
    return None


# The check before a rebuild cuts over (themes plan, 16 Nov 2026): more unthemed than this keeps the live run.
MAX_UNTHEMED = 0.10


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Relatedness board: profiles are the SEC reading service's answers, so "
                                            "this board calls no model; only theme naming does (its Settings pair)")
    p.add_argument("--run", action="store_true", help="run the profile job")
    p.add_argument("--limit", type=int, default=None,
                   help="with --run: no model is called; on the DeepSeek path it keeps only the first N names "
                        "(a partial payload)")
    p.add_argument("--cap", type=float, default=None, help="accepted with --run; no effect, the board calls no model")
    p.add_argument("--score", action="store_true",
                   help="rescore every pair from the stored profiles and persist the scores, the vectors and the "
                        "payload: no LLM call, no download, no cost (the scoring step of #884, by hand, only when "
                        "the SEC reads brought something new)")
    p.add_argument("--force", action="store_true",
                   help="with --score: rescore although no profile is newer than the saved payload")
    p.add_argument("--status", action="store_true", help="show the saved payload (as_of, n, similarity)")
    p.add_argument("--name-themes", action="store_true",
                   help="LLM-name the current (or --run-id) theme run only")
    p.add_argument("--rebuild-themes", action="store_true",
                   help="build a new NMF run and switch to it atomically (refused if empty)")
    p.add_argument("--cutover", action="store_true",
                   help="finish a shadow --run-id (labels, ETFs) and switch to it; the "
                        "current run is refused")
    p.add_argument("--adopt-medium-from", default=None, metavar="ID",
                   help="with --cutover/--rebuild-themes: adopt medium catalog from ID")
    p.add_argument("--name", action="store_true",
                   help="with --rebuild-themes, also LLM-name the new run")
    p.add_argument("--run-id", default=None, help="theme run id (default: current)")
    from .themes import COARSE_MODES, DEFAULT_FIT, METHODS, NMF_INITS, NmfFit
    p.add_argument("--coarse", choices=COARSE_MODES, default="nmf",
                   help="coarse level at --cutover / --rebuild-themes: nmf (agglomerative + rebalance, default) "
                        "or sector (one coarse per Morningstar sector, #108)")
    p.add_argument("--method", choices=METHODS, default="nmf",
                   help="with --rebuild-themes: the fine cut, nmf (tags) or embedding (stored vectors, k-means)")
    p.add_argument("--compare-themes", default=None, metavar="A,B",
                   help="print two theme runs side by side; writes nothing")
    p.add_argument("--backfill-member-ranks", action="store_true",
                   help="fill the NULL member ranks of the current (or --run-id) theme run; store-only (#2367)")
    p.add_argument("--build-only", action="store_true",
                   help="with --rebuild-themes: write the shadow run only (no cutover, no naming)")
    pick = p.add_mutually_exclusive_group()
    warn = (" With --run: a full Fetch of exactly these names (SEC filings, the reading service's profiles) that "
            "replaces every peer score and relatedness_latest.json until the next default run.")
    pick.add_argument("--floor", type=_floor, default=None, metavar="M",
                      help="operating names with a market cap >= M USD millions (default: no floor, every member)."
                           + warn)
    pick.add_argument("--tickers", default=None, metavar="A,B",
                      help="exactly these tickers, comma-separated." + warn)
    p.add_argument("--nmf-init", choices=NMF_INITS, default=None,
                   help=f"with --rebuild-themes: the NMF init (default {DEFAULT_FIT.init})")
    p.add_argument("--k-medium", type=_k_medium, default=None, metavar="N",
                   help="the medium theme cut of a --rebuild-themes run (default: the engine's "
                        "max(2, n_fine // 2)); still clamped below the realised fine count")
    p.add_argument("--nmf-max-iter", type=_max_iter, default=None, metavar="N",
                   help=f"with --rebuild-themes: the NMF iterations (default {DEFAULT_FIT.max_iter})")
    p.add_argument("--provider", choices=tuple(writers.WRITERS), default=None,
                   help="the --run path (see --limit); no model is called either way (#1520). Theme naming runs on "
                        "its own Settings pair (job relatedness.naming) and refuses --provider")
    args = p.parse_args(argv)
    explicit = args.provider
    # --run writes with the board's writer unless --provider names one (#360). ``--score`` and ``--status`` write
    # no profile, but both name the board's writer (the payload, the banner), so they read the same setting.
    # Theme naming reads its own pair (``core.llm_jobs``, job ``relatedness.naming``, #404), which this now asks
    # for: the name here decides what the banner says, and it was the hard-coded paid ``deepseek``, so
    # ``--name-themes`` printed the off-peak gate of a writer the naming run was not calling (avo, 20 Nov 2026:
    # "Fetch ve build sirasinda deepseek api kullanilan islem kalmasin hepsi evren deepseek olmali").
    if (args.run or args.score or args.status) and explicit is None:
        run_writer, run_model = rel_settings.writer()[0], rel_settings.chosen_model()
    elif explicit is None and (args.name_themes or args.name):
        from revenuechaser.core import llm_jobs
        run_writer, run_model = llm_jobs.pair("relatedness.naming")[0], None
    else:
        run_writer, run_model = explicit or writers.DEFAULT, None
    if explicit == "evren" and not args.run:
        p.error(f"--provider {explicit} goes with --run only")
    if explicit and (args.name_themes or args.name):
        # Naming reads its own pair; a --provider here was printed in the banner and never called (#2257 F4).
        p.error("--provider does not go with theme naming: it runs on its Settings pair (relatedness.naming)")
    if args.run and run_writer != "deepseek":
        if explicit and args.cap is not None:
            p.error(f"--cap is USD and DeepSeek's only; with --provider {explicit}, --limit N caps the calls")
        if args.limit is not None and args.limit < 1:
            p.error("--limit N needs N >= 1: the most calls this run makes")
    # ``--score`` is the Fetch's scoring half alone: it writes, so it takes no selection and no cap, and it
    # never runs beside the profile job.
    if args.score and (args.run or args.rebuild_themes or args.cutover or args.name_themes or args.status
                       or args.compare_themes):
        p.error("--score runs on its own: it writes the scores of the stored profiles and calls no writer")
    if args.score and (args.cap is not None or args.limit is not None or args.provider):
        p.error("--score makes no call: --cap, --limit and --provider do not go with it")
    if args.score and (args.floor is not None or args.tickers):
        p.error("--score scores the whole board: --floor / --tickers do not go with it")
    if args.force and not args.score:
        p.error("--force goes with --score")
    chosen = _selection(args)
    if chosen == []:      # an empty list must never fall back to a default selection downstream
        p.error("--floor / --tickers selected no names")
    if chosen is not None and (args.status or args.name_themes or args.cutover
                               or not (args.run or args.rebuild_themes)):
        p.error("--floor / --tickers go with --run or --rebuild-themes only")
    if args.build_only and not args.rebuild_themes:
        p.error("--build-only goes with --rebuild-themes")
    if args.coarse != "nmf" and not (args.cutover or (args.rebuild_themes and not args.build_only)):
        p.error("--coarse goes with --cutover or --rebuild-themes (not --build-only)")
    if (args.nmf_init is not None or args.nmf_max_iter is not None) and not args.rebuild_themes:
        p.error("--nmf-init / --nmf-max-iter go with --rebuild-themes only")
    if args.k_medium is not None and not args.rebuild_themes:
        p.error("--k-medium goes with --rebuild-themes only")
    fit = NmfFit(init=args.nmf_init or DEFAULT_FIT.init, max_iter=args.nmf_max_iter or DEFAULT_FIT.max_iter)
    if args.build_only and (args.name or args.adopt_medium_from):
        p.error("--build-only writes the shadow run only: --name and --adopt-medium-from belong to "
                "--name-themes / --cutover")

    if args.backfill_member_ranks:
        if any((args.run, args.score, args.status, args.name_themes, args.rebuild_themes, args.cutover,
                args.compare_themes, args.provider, args.name, args.adopt_medium_from,
                args.cap is not None, args.limit is not None, args.method != "nmf")):
            p.error("--backfill-member-ranks runs on its own (with --run-id at most)")
        from . import store_reads as sr, themes
        try:
            run_id = args.run_id or themes.current_run_id()
        except Exception as exc:  # noqa: BLE001 - the strict read of the pinned run (#2433)
            print(json.dumps({"error": f"cannot read the current theme run: {exc}"}, ensure_ascii=False))
            return 1
        if not run_id:
            print(json.dumps({"error": "no run_id / no current theme run"}, ensure_ascii=False))
            return 1
        from revenuechaser.core import rawstore
        if rawstore.get(sr.THEME_RUNS, run_id) is None:
            print(json.dumps({"error": f"unknown theme run: {run_id!r}"}, ensure_ascii=False))
            return 1
        ranked = themes.backfill_member_ranks(run_id)
        members = sr.run_rows(sr.THEME_MEMBERS, run_id)
        caps = themes._universe_caps()
        print(json.dumps({"run_id": run_id, "ranked": ranked, "members": len(members),
                          "with_cap": sum(1 for m in members if caps.get(m["ticker"]) is not None),
                          "unranked_after": sum(1 for m in members if m.get("rank") is None)}, ensure_ascii=False))
        left = sum(1 for m in members if m.get("rank") is None)
        return 1 if left else 0

    if args.score:
        t0 = time.monotonic()
        try:
            payload = engine.score(only_if_new=not args.force, provider=run_writer, **_model_kw(run_model))
        except engine.AlreadyRunning as exc:
            # A Fetch or another scoring run holds the board's lock: nothing was written (as RC-Forecast-Outcomes).
            print(json.dumps({"skipped": str(exc)}, ensure_ascii=False))
            return 3
        out = {"n": payload.get("n"), "pairs": payload.get("n_pairs"), "scored": payload.get("n_scored"),
               "similarity": payload.get("similarity"), "as_of": payload.get("as_of"),
               "seconds": round(time.monotonic() - t0, 1)}
        if payload.get("skipped"):
            out["skipped"] = payload["skipped"]
        print(json.dumps(out, ensure_ascii=False))
        return 0

    if run_writer == "evren":
        print(f"EVREN (model {run_model or evren.MODEL}): no fee, no off-peak gate, no call cap"
              + (f" beyond --limit {args.limit}." if args.limit else "."))
    else:
        print(offpeak.describe())
        if not offpeak.is_off_peak() and deepseek.peak_override_active():
            print("Peak override ON (set from the Hermes usage card) — DeepSeek calls "
                  "will run at the 2x peak rate until this window ends.")
    if args.status:
        saved = engine.load_payload()
        print(json.dumps({k: saved.get(k) for k in ("as_of", "n", "pending", "similarity")}, ensure_ascii=False))
        return 0

    if args.compare_themes:
        from . import themes
        a, _, b = args.compare_themes.partition(",")
        if not (a and b):
            p.error("--compare-themes takes two run ids: A,B")
        print(json.dumps(themes.compare_runs(a, b), ensure_ascii=False, indent=1))
        return 0

    if args.name_themes:
        from . import naming, themes
        try:
            run_id = args.run_id or themes.current_run_id()
        except Exception as exc:  # noqa: BLE001 - the strict read of the pinned run (#2433)
            print(json.dumps({"error": f"cannot read the current theme run: {exc}"}, ensure_ascii=False))
            return 1
        try:
            named = naming.name_themes(run_id)
        except deepseek.DeepSeekAuthError as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 1
        print(_summary(**named))
        return 0

    live = None
    if args.cutover or (args.rebuild_themes and args.run_id) or args.adopt_medium_from == "current":
        from . import themes
        try:
            live = themes.current_run_id()
        except Exception as exc:  # noqa: BLE001 - a guard that cannot read the live run must not act (#2433)
            print(json.dumps({"error": f"cannot read the current theme run: {exc}"}, ensure_ascii=False))
            return 1
    if args.adopt_medium_from == "current":
        # Resolved before --cutover too: finalize_run got the literal "current" and adopted nothing (#2417).
        args.adopt_medium_from = live

    if args.cutover:
        from . import themes
        run_id = args.run_id or live
        if not run_id:
            print(json.dumps({"error": "no run_id / no current theme run"},
                             ensure_ascii=False))
            return 1
        if run_id == live:
            print(json.dumps({"error": f"theme run {run_id!r} is the current (live) run; "
                              "--cutover would rewrite it in place. Build a new run "
                              "with --rebuild-themes (or pass another --run-id)."},
                             ensure_ascii=False))
            return 1
        try:
            unthemed, themed = themes.unthemed_count(run_id)
        except Exception as exc:  # noqa: BLE001 - a check that cannot read the profiles must not let the switch by
            print(json.dumps({"error": f"cannot count the unthemed companies: {exc}"}, ensure_ascii=False))
            return 1
        share = unthemed / max(1, themed + unthemed)
        if share > MAX_UNTHEMED:
            # The rebuild path's check, now on --cutover too (#2257 F1, #2264 BD-P8-F2).
            from . import store_reads as sr
            if not sr.member_count_of_run(run_id):   # a mistyped id reads as 100 % unthemed: say what it is
                print(json.dumps({"error": f"theme run {run_id!r} has no members; cutover refused"},
                                 ensure_ascii=False))
                return 1
            print(json.dumps({"error": f"run {run_id!r} leaves {share:.0%} of the profiled companies unthemed "
                              f"(limit {MAX_UNTHEMED:.0%}); not cut over, the live run stays"}, ensure_ascii=False))
            return 1
        try:
            print(_summary(**themes.finalize_run(run_id, args.adopt_medium_from, coarse=args.coarse)))
        except ValueError as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 1
        return 0

    if args.rebuild_themes:
        from . import naming, themes
        if args.run_id and args.run_id == live:
            print(json.dumps({"error": f"theme run {args.run_id!r} is the current "
                              "(live) run; a rebuild would blank it in place. "
                              "Use a new --run-id."}, ensure_ascii=False))
            return 1
        built = themes.build_shadow(run_id=args.run_id, universe=chosen, fit=fit, k_medium=args.k_medium,
                                    method=args.method)
        run_id = built.get("run_id")
        if not run_id:
            print(json.dumps(built, ensure_ascii=False))
            return 0
        cuts = {"k_fine": built.get("k_fine"), "k_medium": built.get("k_medium"),
                "k_medium_requested": (built.get("k_medium_requested")
                                       if built.get("k_medium_requested") is not None else "default")}
        if args.build_only:
            print(_summary(run_id=run_id, themes=built.get("themes"), unthemed=built.get("unthemed"),
                           out_of_universe=built.get("out_of_universe"), fit=built.get("fit"), **cuts))
            return 0
        share = built.get("unthemed", 0) / max(1, built.get("n", 0) + built.get("unthemed", 0))
        if share > MAX_UNTHEMED:
            print(json.dumps({"error": f"run {run_id!r} leaves {share:.0%} of its companies unthemed "
                              f"(limit {MAX_UNTHEMED:.0%}); not cut over, the live run stays"}, ensure_ascii=False))
            return 1
        try:
            cut = themes.finalize_run(run_id, args.adopt_medium_from, coarse=args.coarse)
        except ValueError as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 1
        out = {"run_id": run_id, "themes": built.get("themes"), **cuts,
               "rows": cut.get("rows"), "named": 0, "pending": 0,
               "next_off_peak": None, "unthemed": built.get("unthemed"),
               "out_of_universe": built.get("out_of_universe"), "fit": built.get("fit"),
               "coarse": cut.get("coarse"), "k_coarse": cut.get("k_coarse")}
        if args.adopt_medium_from:
            out.update(adopted=cut.get("adopted"),
                       fines_reparented=cut.get("fines_reparented"),
                       dropped_mediums=cut.get("dropped_mediums"))
        if args.name:
            try:
                out.update(naming.name_themes(run_id))
            except deepseek.DeepSeekAuthError as exc:
                out["error"] = str(exc)
                print(_summary(**out))
                return 1
        print(_summary(**out))
        return 0

    if not args.run:
        print("use --run [--limit N] [--cap USD], --status, --name-themes, "
              "--rebuild-themes or --cutover")
        return 0

    if run_writer != "deepseek":
        return _free_run(run_writer, chosen, args.limit, run_model)
    return _deepseek_run(chosen, args.limit, args.cap, run_model)


def _model_kw(model: str | None) -> dict:
    """The board's model (#360) as a keyword, only when one is saved: a run without one is called as before."""
    return {"model": model} if model else {}


def _deepseek_run(chosen, limit, cap, model: str | None = None) -> int:
    try:
        payload = engine.run(tickers=chosen, limit=limit, usd_cap=cap, provider="deepseek", **_model_kw(model))
    except engine.AlreadyRunning as exc:
        # Not green: nothing ran. (An off-peak deferral is different: it exits 0 below.)
        print(json.dumps({"skipped": str(exc)}, ensure_ascii=False))
        return 1
    done = payload.get("n")
    pending = payload.get("pending") or 0
    reason = payload.get("stopped_reason")
    if reason or pending > 0:
        # Work left: one JSON object naming what is done, what is pending and why. Green: the board stops on no
        # failure of its own since #1520, and the exits for one went with #2369 (C-F1: pending is the normal state).
        out = {"done": done, "pending": pending,
               "next_off_peak": payload.get("next_off_peak")}
        if reason:
            out["stopped_reason"] = reason
        if payload.get("error"):
            out["error"] = payload["error"]
        print(json.dumps(out, ensure_ascii=False))
        return 0
    print(json.dumps({"n": done, "pending": pending,
                      "next_off_peak": payload.get("next_off_peak")},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
