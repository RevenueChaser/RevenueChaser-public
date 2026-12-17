"""Root test configuration — offline enforcement, shared fixtures, HTTP mocking.

The unit suite never touches the network. ``core/providers/*`` are mocked at the
``httpx`` boundary (never at rule-math level), and the shared fixtures under
``core/tests/fixtures/`` provide canned inputs.

Testing a live API is out of scope here: write it as a standalone script under
``core/`` and run it deliberately, never as part of ``pytest``.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "core" / "tests" / "fixtures"

# The scratch root this process is responsible for removing at session end, or None when the
# root was inherited from a parent process (an xdist worker) and is not ours to touch.
# Until this existed, one rc-pytest-* directory leaked per pytest process: 917 of them, and
# pytest's own basetemp on top, had collected in the system temp dir by 2026-10-23.
SCRATCH_ROOT: Path | None = None
SCRATCH_PREFIX = "rc-pytest-"


def _redirect_data_roots() -> None:
    # Redirect BOTH data roots at a session temp dir before anything imports
    # RevenueChaser. ``isolate_rawstore`` below only ever covered the DuckDB
    # file: every ``*_LATEST`` artifact constant still resolved to the real
    # ``.cache/``, so a route test hitting ``?refresh=1`` unlinked the
    # developer's actual rendered boards and a runner test overwrote them.
    # These are read once, at import, by core/config.py — which is why this has
    # to happen here, when the root conftest is imported, and not in a fixture or in
    # pytest_configure: a package conftest named on the command line (e.g.
    # module_comovement/tests) imports core.config before pytest_configure runs.
    _root = Path(tempfile.mkdtemp(prefix=SCRATCH_PREFIX))
    # Named exactly like the real roots so core/tests/test_store_layout.py's
    # "DATA_DIR is the .store folder" guard keeps asserting something.
    os.environ.setdefault("RC_STORE_DIR", str(_root / ".store"))
    os.environ.setdefault("RC_CACHE_DIR", str(_root / ".cache"))
    os.environ.setdefault("RC_EDGAR_DOCS_DIR", str(_root / "edgar_docs"))
    # Same for the SPX Gamma tree (UW day files, brier.json): the backup mirrors it (#276), and an
    # unredirected test once wrote into the real brier.json (G1). Tests that pass their own root still win.
    os.environ.setdefault("SPX_GAMMA_DATA_ROOT", str(_root / "spx_gamma"))
    # The market store's SSD and HDD roots (#206).
    os.environ.setdefault("RC_MARKET_DIR", str(_root / "market"))
    os.environ.setdefault("RC_MARKET_RAW_DIR", str(_root / "market_raw"))
    # The per-DuckDB storage root is the server's (its paths file): a test never inherits it, so no test resolves a
    # dataset folder onto the live disk. The tests of the layout set ``config.STORAGE_DIR`` themselves.
    os.environ.pop("RC_STORAGE_DIR", None)
    # A runner's disk is not the server's: the free-space floor of a build is the server's rule, not a test's.
    os.environ["RC_BUILD_MIN_FREE"] = "1KB"
    # The backup start gate (#212) is the server's rule too: a runner has no backup folder at all, and a
    # developer's .env may name a real one, so leaving it on would make every Fetch test depend on the host.
    # Off for the suite; the tests of the gate itself delete this and set what they mean to test.
    os.environ["RC_BUILD_BACKUP_GATE"] = "0"
    # The kernel journal a lost run's note asks about (#815) is the server's, not a runner's: a test may not
    # depend on what a host logged, so the read is off and ``core/oom.py`` is tested through its own text.
    os.environ["RC_OOM_JOURNAL"] = "0"
    # The sec/forms item cutter is edgartools in a venv of its own on the server (#754), which no runner has: the
    # suite cuts with our own rule, and the tests of the edgartools path set the mode and fake the worker.
    os.environ["RC_SEC_FORMS_CUTTER"] = "header"
    # The ops store on Redis (master plan Order 3): never the server's named namespace (a .env with
    # RC_REDIS_NAMESPACE=rc:ops:live would send every test write there), and a prefix of this run's own under the
    # per-root namespaces, because a green run removes its tmp_paths and the next run reuses the same paths.
    os.environ["RC_REDIS_NAMESPACE"] = ""
    os.environ.setdefault("RC_REDIS_ROOT_PREFIX", f"rc:test:{uuid.uuid4().hex[:12]}")
    # rawstore applies the whole schema manifest on a process's first store
    # call (~1 s on a fresh file). Every test gets a fresh DB, so that would add
    # minutes to the suite; tests that need the manifest call
    # ``ensure_all_tables()`` (see the ``rawstore_tmp_db`` fixture), and
    # core/tests/test_rawstore_storage.py turns auto-ensure back on to test it.
    os.environ.setdefault("RC_STORE_AUTO_ENSURE", "0")

    global SCRATCH_ROOT
    in_use = Path(os.environ["RC_STORE_DIR"]).parent
    if in_use != _root:
        # An earlier import of this file already redirected the roots — pytest loads the rootdir
        # conftest, and the package imports it as revenuechaser.conftest as well — so every
        # setdefault above was a no-op and the root just made is unused. Remove it here instead of
        # leaking it, and keep the root the environment points at.
        shutil.rmtree(_root, ignore_errors=True)
    # Whoever created the root removes it, and only them. CI runs `pytest -n auto`, where the xdist
    # controller creates the root and every worker inherits RC_STORE_DIR through its environment:
    # without this, each worker would remove the shared root at its own session end and the first
    # one to finish would pull the scratch out from under the workers still running.
    owner = os.environ.get("RC_PYTEST_SCRATCH_OWNER")
    if owner is None and in_use == _root:
        # We made the root this run is using, so we own removing it, and any process we start can
        # see that it does not. Claimed only when the root is ours: a root handed to us without this
        # marker belongs to whoever prepared it.
        os.environ["RC_PYTEST_SCRATCH_OWNER"] = owner = str(os.getpid())
    owned = owner == str(os.getpid())
    # None when the root was inherited, or when something outside the suite set RC_STORE_DIR:
    # in neither case is that directory ours to remove.
    SCRATCH_ROOT = in_use if owned and in_use.name.startswith(SCRATCH_PREFIX) else None


_redirect_data_roots()
# The UW client is frozen by default (core/providers/unusual_whales.py ``frozen``); its tests run it unfrozen against
# mocks. Set here, at import, so the e2e tier's child processes inherit it too. test_uw_frozen.py covers the default.
os.environ.setdefault("RC_UW_FROZEN", "0")


def _remove_scratch_root(root: Path | str | None) -> None:
    """Remove a scratch root. Never raises, and never touches a directory it did not name."""
    if root is None:
        return
    root = Path(root)
    # A wrong path here would delete real data, so the name is the gate, not the caller.
    if not root.name.startswith(SCRATCH_PREFIX):
        return
    # ignore_errors: on Windows a subprocess the suite started may still hold a DuckDB file open,
    # and scratch left behind is not worth failing a green run over. scripts/clean_test_scratch.py
    # is the broom for whatever survives.
    shutil.rmtree(root, ignore_errors=True)


def pytest_sessionfinish(session, exitstatus):
    _remove_scratch_root(SCRATCH_ROOT)


NETGUARD_DIR = Path(__file__).resolve().parent / "module_testing" / "netguard"


def _load_netguard():
    """The guard module: the one this process's ``site`` already imported as ``sitecustomize`` (an xdist worker, or
    a pytest started by a test), else a fresh load of the file, never a system ``sitecustomize``."""
    import importlib.util
    import sys
    mod = sys.modules.get("sitecustomize")
    if getattr(mod, "RC_NETGUARD", False):
        return mod
    spec = importlib.util.spec_from_file_location("rc_netguard", NETGUARD_DIR / "sitecustomize.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_netguard = _load_netguard()
NetworkAccessAttempted = _netguard.NetworkAccessAttempted


def pytest_configure(config):
    """Isolate the data roots, then make any real network access fail loudly.

    Credentials are always present at run time (``core/config.py`` calls
    ``load_dotenv()`` on import), so nothing stops a stray live call except this.
    Mock at the HTTP boundary instead — see the ``mock_httpx`` fixture below.
    """
    # The end-to-end tier (RC_E2E=1) runs a real dashboard against a real local
    # mock-provider server, so loopback must stay open there. Everything that is
    # not loopback still fails loudly — an e2e test reaching the real internet is
    # as much a bug as a unit test doing it. The ops store's Redis (RC_REDIS_URL)
    # is the one other address allowed (module_testing/netguard/sitecustomize.py).
    _netguard.install(loopback=os.environ.get("RC_E2E") == "1")
    # #258: every Python child the suite starts installs the same guard at startup, loopback open there.
    os.environ["RC_NETGUARD"] = "1"
    paths = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p and p != str(NETGUARD_DIR)]
    os.environ["PYTHONPATH"] = os.pathsep.join([str(NETGUARD_DIR), *paths])


def pytest_collection_modifyitems(config, items):
    """CI splits the unit tier into parallel jobs: RC_SHARD="i/n" keeps only this shard's files (tests.yml)."""
    shard = os.environ.get("RC_SHARD")
    if not shard:
        return
    from revenuechaser.scripts.select_tests import in_shard

    keep = [it for it in items if in_shard(it.nodeid, shard)]
    # A FULL shard that keeps nothing would exit 5, which tests.yml counts as a pass: a broken shard filter would run
    # 0 tests and merge-gate go green (Muse extra scan 3, xs3-42-I3). SELECTIVE may leave a shard empty on purpose.
    if os.environ.get("MODE") == "FULL" and items and not keep:
        raise pytest.UsageError(f"RC_SHARD={shard} keeps none of the {len(items)} collected tests in a FULL run")
    if len(keep) < len(items):
        config.hook.pytest_deselected(items=[it for it in items if not in_shard(it.nodeid, shard)])
        items[:] = keep


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    """Path to ``core/tests/fixtures/`` (uw/edgar/yfinance replay live here later)."""
    return FIXTURES_DIR


@pytest.fixture
def golden_dir(fixtures_dir: Path) -> Path:
    return fixtures_dir / "golden"


@pytest.fixture(autouse=True)
def isolate_rawstore(tmp_path):
    """Point the store directory (the board files, ``boards/<board>.duckdb``) at a per-test temp dir — for EVERY test.

    Autouse on purpose: a test that forgets to ask for isolation would read (and could write) the developer's real
    board files. Kept **per-test** (never per-session): a shared DuckDB file across parallel workers would hit the
    single-writer lock. Yields the store directory.
    """
    from revenuechaser.core import rawstore
    mp = pytest.MonkeyPatch()  # its own instance: a test's monkeypatch.undo()
    mp.setattr(rawstore, "STORE_DIR", tmp_path)  # must not un-isolate
    try:
        yield Path(tmp_path)
    finally:
        mp.undo()


@pytest.fixture(autouse=True)
def _seeded_universe_market():
    """The caps and prices a test seeded with ``rcdata/tests/universe_store`` rows, where the served prices file has
    none for the ticker (the part the old ``equity_universe`` table played before #860). Cleared per test."""
    from revenuechaser.core import spine_reads
    from revenuechaser.rcdata.tests import universe_store
    universe_store.MARKET.clear()
    real = spine_reads.latest_market

    def latest_market(tickers):
        wanted = [str(t).strip().upper() for t in tickers if str(t or "").strip()]
        got = real(wanted)
        for t in wanted:
            m = universe_store.MARKET.get(t)
            if not m:
                continue
            row = got.setdefault(t, {"ticker": t, "price": None, "market_cap": None, "issuer_market_cap": None})
            for key, seeded in (("price", m["price"]), ("market_cap", m["market_cap"]),
                                ("issuer_market_cap", m["market_cap"])):
                if row.get(key) is None:           # a served value wins; the seeded one fills only a gap
                    row[key] = seeded
        return got

    mp = pytest.MonkeyPatch()
    mp.setattr(spine_reads, "latest_market", latest_market)
    try:
        yield
    finally:
        mp.undo()
        universe_store.MARKET.clear()


@pytest.fixture
def sqlite_ops(monkeypatch):
    """The ops store on ``ops.sqlite`` whatever ``RC_REDIS_URL`` says: for a test about the file itself (WAL, locks,
    the schema stamp and its upgrades, the SQLite backup), which only that backend has. Every other test runs on the
    backend the environment configures (CI: Redis)."""
    monkeypatch.delenv("RC_REDIS_URL", raising=False)


@pytest.fixture(autouse=True)
def isolate_ops(tmp_path):
    """Give every test its own market root, so its ``ops.sqlite`` (the watch lists, the queue) is its own.

    The watch lists live in ``ops.sqlite`` since PR 4, and LEAPS, Earnings and the dashboard's toggle read and write
    them, so a list one test left would be the next test's input. Both market roots move (``rcdata`` reads
    ``config.MARKET_DIR`` at call time); the read log moves too, or its exit flush would write into the per-process
    root after the session removed it. Nothing is created until a test writes. A test's own ``monkeypatch`` still wins.
    """
    from revenuechaser.core import config
    from revenuechaser.rcdata import ops
    mp = pytest.MonkeyPatch()
    mp.setattr(config, "MARKET_DIR", tmp_path / "market")
    mp.setattr(config, "MARKET_RAW_DIR", tmp_path / "market_raw")
    mp.setattr(config, "STORAGE_DIR", None)
    mp.setattr(ops, "read_log", ops.ReadLog(process="test"))
    try:
        yield config.MARKET_DIR
    finally:
        mp.undo()


# #111: six boards keep the same ``<PREFIX>_LATEST`` / ``<PREFIX>_JSON`` pair twice, in ``app/runners.py`` and in
# their own config, and different code reads each copy, so both copies are redirected together.
BOARD_ARTIFACT_PAIRS = (("FUNDAMENTALS", "module_fundamentals"), ("SWING", "module_swing_potential"),
                        ("COMOVEMENT", "module_comovement"), ("VALUE_CHAIN", "module_value_chain"),
                        ("RELATEDNESS", "module_relatedness"), ("OIPD", "module_oipd"))


@pytest.fixture(autouse=True)
def seeded_map_lists(request, monkeypatch):
    """The Sector Rotation map and its industry layer read as the seed in ``core/rotation_reference.py``: at run
    time they are avo's two watch lists (plan v5 step 7b), which a test's empty store does not hold. A test of the
    list read itself is marked ``map_lists_from_store`` and fills its own file."""
    from revenuechaser.core import rotation_reference
    rotation_reference._CACHE.clear()
    if "map_lists_from_store" not in request.keywords:
        monkeypatch.setattr(rotation_reference, "_rows", rotation_reference.seed_sections)


@pytest.fixture(autouse=True)
def isolate_board_artifacts():
    """Point both copies of the six boards' artifact paths, and Asymmetric Growth's and SEC 13F's, at a folder of
    this test's own.

    Autouse for the reason ``isolate_rawstore`` is: the data-root redirect is one folder per process, so a payload
    one test saved was what the next test's Refresh read, and a Refresh test could pass on that leftover (#111). The
    folder sits inside the cache root and keeps each path's place below it, so code that takes a path relative to
    ``OUTPUT_DIR`` and the store-layout guard both still hold. A test that sets its own path still wins: its
    ``monkeypatch`` runs after this. The folder is removed when the test ends.
    """
    import importlib
    import uuid

    from revenuechaser.core import config
    root = Path(config.OUTPUT_DIR)
    dest = root / "per-test" / uuid.uuid4().hex
    runners = importlib.import_module("revenuechaser.app.runners")
    mp = pytest.MonkeyPatch()
    for prefix, module in BOARD_ARTIFACT_PAIRS:
        cfg = importlib.import_module(f"revenuechaser.{module}.config")
        for attr in (f"{prefix}_LATEST", f"{prefix}_JSON"):
            for mod in (runners, cfg):
                mp.setattr(mod, attr, dest / Path(getattr(mod, attr)).relative_to(root))
    # Asymmetric Growth's two paths live on the runners only (the board has no config module of them). Left in the
    # process root, two files' AG tests on two xdist workers wrote and unlinked the same file (a setup error seen
    # under ``-n 4``, 28 Oct 2026).
    for attr in ("ASYMMETRIC_GROWTH_LATEST", "ASYMMETRIC_GROWTH_JSON"):
        mp.setattr(runners, attr, dest / Path(getattr(runners, attr)).relative_to(root))
    # The 13F board the same way: nine test files write it through ``runners.run_sec_13f_latest``, whose page the
    # 13F report writes under its own ``OUTPUT_DIR``; one of them read another worker's page under ``-n 4``
    # (``test_an_outage_keeps_stored_names_and_shows_the_health_banner``, 28 Oct 2026).
    sec13f_report = importlib.import_module("revenuechaser.module_sec_13f.report")
    mp.setattr(runners, "SEC_13F_LATEST", dest / Path(runners.SEC_13F_LATEST).relative_to(root))
    mp.setattr(sec13f_report, "OUTPUT_DIR", dest / Path(sec13f_report.OUTPUT_DIR).relative_to(root))
    # Earnings Radar the same way, and for the same reason. ``report.export_html`` names its page from a
    # second-resolution timestamp (``earnings/revenue_chaser_%Y%m%d_%H%M%S.html``) and the caller reads that path
    # back; nine test files render one, ``--dist loadfile`` puts each file on a different worker, and in the process
    # root two workers rendering in the same second write and read one file. That is how
    # ``test_the_dollar_volume_help_names_the_premium_it_reads`` read a page rendered without ``filter_stats`` and
    # failed on the missing gates line (CI run 41034036608, 30 Oct 2026).
    earnings_report = importlib.import_module("revenuechaser.module_earnings_radar.report")
    mp.setattr(earnings_report, "OUTPUT_DIR", dest / Path(earnings_report.OUTPUT_DIR).relative_to(root))
    # The Settings board's disk picture (#434): the storage-picture job's only output, and the journey table reads
    # it on every render. Left in the process root, one test's picture is what the next file's ``collect`` renders,
    # and the test that asserts there is no picture yet would pass or fail on whatever ran before it.
    newdata = importlib.import_module("revenuechaser.module_settings.newdata")
    mp.setattr(newdata, "STORAGE_PICTURE", dest / Path(newdata.STORAGE_PICTURE).relative_to(root))
    dest.mkdir(parents=True, exist_ok=True)     # the 13F page sits at its top, where a test may write it directly
    try:
        yield dest
    finally:
        mp.undo()
        shutil.rmtree(dest, ignore_errors=True)


@pytest.fixture(autouse=True)
def isolate_uw_verify_cache(monkeypatch):
    """The UW client trusts a verified key for 60 s process-wide; never across tests."""
    from revenuechaser.core.providers import unusual_whales
    monkeypatch.setattr(unusual_whales, "_VERIFIED_OK", {})
    # PL1 retry backoff: never really sleep in a test (a test that cares about
    # the delays injects ``sleep=`` or patches ``_sleep`` itself).
    monkeypatch.setattr(unusual_whales, "_sleep", lambda s: None)


@pytest.fixture(autouse=True)
def isolate_sec_breaker():
    """The SEC circuit breaker is process-wide state; one test must not open it for the next."""
    from revenuechaser.core.providers import sec_edgar
    sec_edgar.reset_breaker()
    yield
    sec_edgar.reset_breaker()


@pytest.fixture(autouse=True)
def isolate_yf_session(monkeypatch):
    """The yfinance 401 reset (#402) keeps process-wide "seen" and "reset" times; one test must not arm the next."""
    from revenuechaser.core.providers import yf_session
    monkeypatch.setattr(yf_session, "_STATE", {"seen": float("-inf"), "reset": float("-inf")})


@pytest.fixture(autouse=True)
def isolate_deepseek_gate(tmp_path, monkeypatch):
    """Never read the real Hermes peak-override file from a test.

    If the user flipped "run at peak" on the card, the real file would make every
    peak-gate test pass or fail depending on the time of day.
    """
    monkeypatch.setenv("DEEPSEEK_GATE_FILE", str(tmp_path / "deepseek_gate.json"))


@pytest.fixture(autouse=True)
def empty_my_universe_manual(tmp_path_factory):
    """A test builds My Universe from its own rows, never from the names avo added by hand in the shipped
    ``my_universe_manual.json``: a shipped add of a ticker a fixture does not hold would be a build issue in every
    such test. The test of the shipped file passes its path.

    Three things this must not do, each seen red in CI: import the module (it froze board paths at import time, so
    only an already imported module is patched); write into ``tmp_path`` (a test lists its own folder); ask for
    the ``monkeypatch`` fixture (autouse fixtures run in name order, so that created it before
    ``isolate_board_artifacts`` and a test's own path patch was undone after that fixture's, leaving a stale path).
    """
    import sys
    my_universe = sys.modules.get("revenuechaser.rcdata.build.spine.my_universe")
    if my_universe is None:
        yield
        return
    path = tmp_path_factory.mktemp("manual") / "my_universe_manual.json"
    path.write_text('{"version": 1, "add": [], "remove": []}', encoding="utf-8")
    mp = pytest.MonkeyPatch()
    mp.setattr(my_universe, "MANUAL_FILE", path)
    try:
        yield
    finally:
        mp.undo()


@pytest.fixture(autouse=True)
def _reset_cik_map():
    """The CIK map is cached per process (#301 review MUST-2); no test may inherit another's map."""
    from revenuechaser.core.providers import sec_edgar
    sec_edgar.reset_cik_map()
    yield
    sec_edgar.reset_cik_map()


# The module-level inputs ``ensure_all_tables`` builds a store from. A test that changes one of them before its store
# is made gets the apply run on its own file, never a template built from the unchanged ones.
# NOT covered: the apply's code (``_ddl``, ``_reconcile_table``, ``_apply_views``, ``_sync_tracked`` and the other
# helpers), the stamp constants (``_SCHEMA_FILES``, ``_SCHEMA_STAMP_TABLE``, ``_SCHEMA_STAMP_KEY``) and the
# environment (``RC_STORE_SCHEMA_OK``, ``RC_STORE_SCHEMA_REFUSE``). A test that patches
# one of those before its store exists must carry ``@pytest.mark.rawstore_schema_from_scratch``.
_SCHEMA_INPUTS = ("_SCHEMA_VERSION", "MANIFEST")
SCHEMA_FROM_SCRATCH = "rawstore_schema_from_scratch"


def _canonical(value):
    # Key order is not schema: monkeypatch.delitem's undo puts a MANIFEST entry back at the end.
    if isinstance(value, dict):
        return tuple(sorted((k, _canonical(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_canonical(v) for v in value)
    return value


def _schema_fingerprint() -> str:
    import hashlib
    from revenuechaser.core import rawstore
    inputs = [_canonical(getattr(rawstore, n, None)) for n in _SCHEMA_INPUTS]
    return hashlib.sha256(repr(inputs).encode()).hexdigest()


class RawstoreTemplate:
    """The store files ``ensure_all_tables`` makes on an empty directory, made once per pytest process.

    Built by the apply itself (no copy of its DDL), so a schema change reaches the template with the code, and every
    copy first compares the schema inputs (``_SCHEMA_INPUTS``) with the ones the template was built from. It is built
    fresh in each session and never reused across sessions, which is what keeps it from going stale; the directory
    name (schema version and a hash of ``core/rawstore.py``) only labels it and guards nothing. It lives in this
    process's own pytest basetemp (one per xdist worker), so no worker shares it; a passing run removes it with the
    basetemp, a failing run keeps it there (``tmp_path_retention_policy = failed``).
    """

    def __init__(self, root: Path):
        import hashlib
        from revenuechaser.core import rawstore
        code = hashlib.sha256(Path(rawstore.__file__).read_bytes()).hexdigest()[:12]
        self.dir = root / f"v{rawstore._SCHEMA_VERSION}-{code}"
        self.dir.mkdir(parents=True)
        self.fingerprint = _schema_fingerprint()
        mp = pytest.MonkeyPatch()
        mp.setattr(rawstore, "STORE_DIR", self.dir)
        try:
            rawstore.ensure_all_tables()
        finally:
            mp.undo()
        # What the apply leaves in this process besides the files: the per-(file, table) memo and the "applied" mark.
        # Board files (``boards/<board>.duckdb``, DECISIONS S9) are part of the template too, by their path
        # relative to the store directory.
        self.ready = {(Path(p).relative_to(self.dir).as_posix(), t) for p, t in rawstore._TABLE_READY
                      if Path(p).parent in (self.dir, self.dir / rawstore.BOARDS_DIRNAME)}
        files = [p for p in self.dir.iterdir() if p.is_file()]
        if (self.dir / rawstore.BOARDS_DIRNAME).is_dir():
            files += [p for p in (self.dir / rawstore.BOARDS_DIRNAME).iterdir() if p.is_file()]
        self.files = {p.relative_to(self.dir).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns) for p in files
                      if not p.name.startswith(rawstore._PRESENCE_PREFIX)}

    def copy_to(self, dest: Path) -> bool:
        """Give the store directory ``dest`` its own copy of the template; False when it has to be built from scratch."""
        from revenuechaser.core import rawstore
        if _schema_fingerprint() != self.fingerprint or any((dest / name).exists() for name in self.files):
            return False
        for name in self.files:
            (dest / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.dir / name, dest / name)
        rawstore._TABLE_READY.update((str(dest / name), table) for name, table in self.ready)
        rawstore._ENSURED[str(dest)] = 0.0
        return True

    def unchanged(self) -> bool:
        """True while the template's files are exactly as the build left them."""
        return {name: ((self.dir / name).stat().st_size, (self.dir / name).stat().st_mtime_ns)
                for name in self.files} == self.files


@pytest.fixture(scope="session")
def rawstore_template(tmp_path_factory):
    """The per-process template ``rawstore_tmp_db`` copies. Never open it: a test gets its own copy."""
    return RawstoreTemplate(tmp_path_factory.mktemp("rawstore-template"))


@pytest.fixture
def rawstore_tmp_db(isolate_rawstore, rawstore_template, request):
    """The isolated store directory, with every manifest table created in the board files.

    The files are a copy of ``rawstore_template`` (~2 ms instead of ~1 s for the apply), made in this test's own
    ``tmp_path``: only the template is shared, and no test opens it, so every test still gets a fresh store. The apply
    runs on the test's own file instead when the test is marked ``rawstore_schema_from_scratch`` (it tests the apply or
    a migration itself), when a schema input differs from the template's, or when a store file is already there.
    """
    from revenuechaser.core import rawstore
    if request.node.get_closest_marker(SCHEMA_FROM_SCRATCH) or not rawstore_template.copy_to(Path(rawstore.STORE_DIR)):
        rawstore.ensure_all_tables()
    return isolate_rawstore


class _MockResponse:
    def __init__(self, payload, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code
        self.headers: dict = {}
        self.text = payload if isinstance(payload, str) else ""
        if isinstance(payload, str):
            self.content = payload.encode("utf-8")
        else:
            import json as _json
            self.content = _json.dumps(payload).encode("utf-8")

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=httpx.Request("GET", "http://mock"),
                response=self,
            )

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


@pytest.fixture
def mock_httpx(monkeypatch):
    """Mock ``httpx.get`` at the HTTP boundary.

    Usage::

        add = mock_httpx
        add("/api/v3/sp500_constituent", [{"symbol": "AAPL"}])
        add("data.sec.gov", {"facts": ...})            # substring match

    Unknown URLs return ``200 []``.
    """
    routes: list[tuple[str, object, int]] = []

    def add(url_substring: str, payload, status_code: int = 200) -> None:
        routes.append((url_substring, payload, status_code))

    def fake_get(url: str, *args, **kwargs):
        for sub, payload, status in routes:
            if sub in url:
                return _MockResponse(payload, status)
        return _MockResponse([], 200)

    monkeypatch.setattr("httpx.get", fake_get)
    return add
