"""Every network client of the dashboard side counts its calls on the day's ledger (ops logging plan step 5).

The builder counts each provider request into ``rcdata.ops.provider_calls_daily`` (``ctx.count``,
``base.http_get`` / ``base.http_post``); the dashboard's own clients count into the same row through
``core/providers/spend.py`` (``spend.count``), and DeepSeek through ``core/llm_spend.py``. Until step 5 seven
dashboard clients counted nothing: both OpenFIGI clients, the FDA OOPD search, FRED in the Earnings Radar's macro
read, EVREN (an in-process total that was never written) and the IBKR TWS socket (News headlines, the news tape).
So the Spend card and ``rcdata.caps`` saw only part of what was spent.

This test is written over **source behaviour**, not over a list of the clients that were fixed, so it is red on a
base that still has an uncounted client (``CLAUDE.md`` -> Tests, #1213): every non-test file under ``core/`` and
``module_*/`` that opens a network connection -- an ``httpx`` or ``requests`` call or client (a function-local
``import httpx`` included), ``urllib.request.urlopen``, or ``socket.create_connection`` -- must also reach one of the
ledger's writers in the same file. A new client that forgets to count fails here.

The exceptions are named, each with its reason, and each must still make the call it is excused for:

* ``core/ibkr_login.py``: the gateway login probe, a health check and not a data call (the plan names it);
* the three scripts that queue a job on the app's own dashboard over loopback (``module_spx_gamma/__main__.py``,
  ``module_value_chain/__main__.py``, ``module_news/tape.py``'s ``trigger``): no provider is called, and each
  holds only a loopback base URL.

``module_testing/`` is the test harness (mock provider servers, the e2e driver) and is not scanned.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]

#: The packages scanned: ``core`` and every ``module_*`` package except the test harness.
_SKIPPED_PACKAGES = {"module_testing"}

#: ``httpx.<name>`` / ``requests.<name>`` that send a request, or build the client that sends one.
_HTTP_NAMES = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "request", "stream",
                         "Client", "AsyncClient", "Session"})
_HTTP_MODULES = frozenset({"httpx", "requests"})

#: ``<object>.<method>`` calls that write the day's ledger.
_COUNTERS = frozenset({("spend", "count"), ("llm_spend", "record"), ("ctx", "count"), ("base", "http_get"),
                       ("base", "http_post")})

#: Files that open a connection and are excused, with the reason. Each must still open one (no stale entry).
_NOT_A_PROVIDER = {
    "core/ibkr_login.py": "the IBKR gateway login probe: a health check, not a data call (ops logging plan, step 5)",
    "module_spx_gamma/__main__.py": "queues the spxgamma job on the app's own dashboard over loopback",
    "module_value_chain/__main__.py": "queues the value-chain job on the app's own dashboard over loopback",
    "module_news/tape.py": "queues news_headlines on the app's own dashboard over loopback; its TWS client counts "
                           "in core/providers/ibkr_tws.py",
}
_LOOPBACK = ("http://127.0.0.1", "http://localhost")


def _sources() -> list[Path]:
    tops = [_REPO / "core", *(d for d in sorted(_REPO.glob("module_*"))
                              if d.is_dir() and d.name not in _SKIPPED_PACKAGES)]
    out = []
    for top in tops:
        for path in sorted(top.rglob("*.py")):
            rel = path.relative_to(_REPO)
            if "tests" in rel.parts or path.name.startswith("test_") or path.name == "conftest.py":
                continue
            out.append(path)
    return out


def _dotted(node: ast.AST) -> str:
    """``a.b.c`` of a Name/Attribute chain, else ``""``."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def network_uses(tree: ast.AST) -> list[int]:
    """The line numbers where ``tree`` opens a connection or names a request function (a default argument counts)."""
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            name = _dotted(node)
            head, _, attr = name.rpartition(".")
            if (head in _HTTP_MODULES and attr in _HTTP_NAMES) or name in (
                    "urllib.request.urlopen", "socket.create_connection", "request.urlopen"):
                lines.append(node.lineno)
        elif isinstance(node, ast.ImportFrom) and node.module in (*_HTTP_MODULES, "urllib.request"):
            if any(a.name in _HTTP_NAMES or a.name == "urlopen" for a in node.names):
                lines.append(node.lineno)
    return sorted(set(lines))


def counts(tree: ast.AST) -> bool:
    """Whether ``tree`` calls one of the ledger's writers."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            owner = node.func.value
            if isinstance(owner, ast.Name) and (owner.id, node.func.attr) in _COUNTERS:
                return True
    return False


def _scan() -> dict[str, list[int]]:
    """``{file: [lines]}`` of every scanned file that opens a connection."""
    out = {}
    for path in _sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        uses = network_uses(tree)
        if uses:
            out[path.relative_to(_REPO).as_posix()] = uses
    return out


def test_every_network_client_counts_its_calls():
    uncounted = []
    for rel, lines in _scan().items():
        if rel in _NOT_A_PROVIDER:
            continue
        if not counts(ast.parse((_REPO / rel).read_text(encoding="utf-8"))):
            uncounted.append(f"{rel}:{lines[0]}")
    assert not uncounted, (
        "these files call out over the network and never reach spend.count / llm_spend.record / ctx.count / "
        "base.http_get / base.http_post, so their calls are missing from provider_calls_daily (ops logging plan "
        f"step 5): {uncounted}")


def test_the_scan_sees_the_known_clients():
    """The scan itself must see the shapes it is for, or the test above passes on nothing."""
    seen = _scan()
    for rel in ("core/providers/openfigi.py",              # a function-local ``import httpx``, ``httpx.post``
                "core/identity/sources/openfigi.py",
                "core/providers/fda_orphan.py",            # ``httpx.Client``
                "module_earnings_radar/macro_watch.py",    # a function-local ``import httpx``, ``httpx.get``
                "core/providers/evren.py",
                "core/providers/ibkr_tws.py",              # ``socket.create_connection``
                "core/providers/unusual_whales.py", "core/providers/sec_edgar.py", "core/providers/deepseek.py"):
        assert rel in seen, f"{rel} makes network calls but the scan does not see them"


@pytest.mark.parametrize("rel", sorted(_NOT_A_PROVIDER))
def test_each_exception_still_makes_its_call(rel):
    assert rel in _scan(), f"{rel} no longer opens a connection: drop it from _NOT_A_PROVIDER"


@pytest.mark.parametrize("rel", sorted(r for r in _NOT_A_PROVIDER if r != "core/ibkr_login.py"))
def test_a_loopback_exception_holds_only_a_loopback_url(rel):
    """An excused dashboard script may not grow a provider URL: then it is a client and must count."""
    tree = ast.parse((_REPO / rel).read_text(encoding="utf-8"))
    urls = [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith(("http://", "https://"))]
    assert urls, f"{rel} names no base URL"
    assert all(u.startswith(_LOOPBACK) for u in urls), f"{rel} names a URL off this machine: {urls}"


def test_the_scan_flags_an_uncounted_function_local_client():
    src = "def f():\n    import httpx\n    return httpx.get('https://example.invalid')\n"
    tree = ast.parse(src)
    assert network_uses(tree) == [3] and not counts(tree)
    counted = ast.parse(src + "\ndef g():\n    spend.count('x', calls=1)\n")
    assert counts(counted)


def test_the_scan_flags_a_default_argument_and_a_socket():
    assert network_uses(ast.parse("import httpx\ndef f(post=httpx.post):\n    pass\n")) == [2]
    assert network_uses(ast.parse("import socket\nCONNECT = socket.create_connection\n")) == [2]
    assert network_uses(ast.parse("from urllib.request import urlopen\n")) == [1]
    assert network_uses(ast.parse("import httpx\nE = httpx.HTTPError\n")) == []
