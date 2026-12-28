"""`v2/ledger.json`: nobody can call a v2 board complete while an item of its v1 page is still open.

Every item has an id that never disappears, and one state:

- ``pending``: not looked at yet, or a known gap. Always allowed, so CI is not red for a gap we know.
- ``same``: v2 shows it as v1 does. ``changed``: it looks different; the note names the rule (a line of code as
  ``file.py:12``, a rule of the design contract as ``v2/design/CONTRACT.md §11 "One table, one period"``: its line
  numbers move) or avo's words with their date (``avo 22 Dec 2026``).
- ``left_out``: not moved; the note carries avo's words with their date.
- ``dead_in_v1``: v1 shows it without a source; the note names the evidence (``file.py:12``), v2 keeps the place.
- ``fixed`` / ``not a defect``: only for a VD id, a defect of the v2 screen itself, which is never ``same``.

An id that is not pending says why in ``note`` and what covers it in ``proof``: a CI case as
``path/of/test_file.py::case name`` (a TypeScript title as it is written in the source, a Kotlin test's function name), or ``diff`` for the v1 to v2
comparison of cell texts, only where ``cell`` is true. Several are joined with `` + ``; a tooltip is not a cell text, so
it needs a case. ``left_out`` and ``not a defect`` need no proof: there is nothing on the screen to test.

A board in ``complete`` has no pending id, names in ``compared_at`` the v1 commit it was compared at, and gives for each
shared piece it uses (``shell``: banner, help, watch menu, filters) the proof on that board, because a piece that works
on one board says nothing about the next one. The first board that shows a shared piece marks its id in ``shell``, with
that board's case: the mark says v2 has the piece, not that every board shows it, also where the item reads "on every
board" (SH11). A board without it stays out of ``complete`` until its own proof is there. VIX, Portfolio, Lifecycle and Chart
Setups have no v1 page, so they name no commit. ``shell`` enters ``complete`` like a board, and has to be there once every board is. Ids starting with
K are what only v2 has and a port must not drop.

The test sees whether a mark has its form. Whether the case named really shows the item is for the review of the port.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from revenuechaser.app import dashboard

REPO = Path(__file__).resolve().parents[2]
#: Boards that only v2 has: no v1 page, so no v1 commit to name.
V2_ONLY = {"module_vix", "module_portfolio", "module_lifecycle", "module_chart_setups"}
STATES = {"pending", "same", "changed", "left_out", "dead_in_v1"}
DEFECT_STATES = {"pending", "fixed", "not a defect"}
NO_PROOF = {"left_out", "not a defect"}
FILE_LINE = re.compile(r"[\w/.-]+\.[a-z]\w*:\d+")
CONTRACT_RULE = re.compile(r'CONTRACT\.md §([\d.]*\d) "([^"]+)"')
AVO_DATE = re.compile(r"\bavo,? \d{1,2} [A-Z][a-z]{2} 20\d\d\b")
OFF = (r"\b(?:mark|unittest)\.(?:(?:skip|xfail|live)\b"
       r"|skip[iI]f\((?:.*\bcondition=)?(?:True|1)[,)]|skipUnless\((?:.*\bcondition=)?(?:False|0)[,)])")
TEST_FILE = re.compile(r"(?:.*/)?(?:test_\w+\.py|[\w.-]+\.(?:test|spec)\.tsx?|v2/android/[\w/]+/src/test/[\w/]+Test\.kt)")


def _once(pairs):
    keys = [key for key, _ in pairs]
    assert len(keys) == len(set(keys)), f"written twice: {sorted({k for k in keys if keys.count(k) > 1})}"
    return dict(pairs)


def _read() -> dict:
    return json.loads((REPO / "v2" / "ledger.json").read_text(encoding="utf-8"), object_pairs_hook=_once)


def _python_case(text: str, name: str) -> bool:
    """A test function of that name that pytest collects: no skip, xfail or live on it, its class, its module or in it.

    A skip on a condition (``skipif``, ``importorskip``) is accepted: CI has the Redis and the packages they ask for.
    """
    off = [OFF]

    def is_off(*nodes) -> bool:
        return any(re.search(mark, ast.unparse(node)) for node in nodes for mark in off)

    def names(node) -> list[str]:
        if isinstance(node, (ast.AugAssign, ast.AnnAssign)):    # ``a += x``, ``a: T = x``
            return names(ast.Assign([node.target], node.value))
        targets = node.targets if isinstance(node, ast.Assign) else []
        return [target.id for target in targets if isinstance(target, ast.Name)]

    def not_collected(body) -> bool:
        return any("__test__" in names(node) and ast.unparse(node.value) in ("False", "0") for node in body)

    tree = ast.parse(text)
    if not_collected(tree.body) or any(re.match(r"pytest\.skip\(", ast.unparse(node)) for node in tree.body):
        return False
    scopes = [(tree.body, [])]
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name.startswith("Test") and not not_collected(node.body):
            marks = [line for line in node.body if "pytestmark" in names(line)]
            scopes.append((node.body, node.decorator_list + marks))
        elif names(node) and is_off(node):
            if "pytestmark" in names(node):
                return False
            off += [rf"\b{re.escape(mark)}\b" for mark in names(node)]    # a mark by a name

    return name.startswith("test_") and any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
        and not is_off(*marks, *node.decorator_list)
        and not any(re.search(r"\bpytest\.(?:skip|xfail)\(", ast.unparse(line)) for line in node.body)
        for body, marks in scopes for node in body)


def _web_case(text: str, name: str) -> bool:
    """The title of a ``test(`` or ``it(`` call, plain or with ``.each``; not one in a comment or a skipped describe.

    shortcut: a bare ``test.skip()`` refuses every case of its file, also when it stands in one test's body; no file
    has one. Look for the block around it when one does.
    """
    text = re.sub(r"^\s*/\*.*?\*/", "", text, flags=re.M | re.S)
    if re.search(r"^(?!\s*\*)(?:(?!//).)*\b(?:test|it)\.(?:skip|fixme|fail)\(\s*(?:\)|true\b)", text, re.M):
        return False
    text = re.sub(r"^([ \t]*)(?:test\.)?describe\.(?:(?:serial|parallel)\.)?(?:skip|fixme)\b"
                  r"(?:[^\n]*\}[ \t]*(?:,[^\n]*)?\)[ \t]*;?[ \t]*(?://[^\n]*)?$"
                  r"|.*?^\1(?:\}(?:,[^\n]*)?)?\))", "", text, flags=re.M | re.S)
    call = rf"^[^\n]*?(?<![\w.$])(?:test|it)(?:\.each\([^)]*\))?\(\s*(['\"`]){re.escape(name)}\1\s*,"
    return any(not re.search(r"(?<!:)//|^\s*\*", hit[0][:hit[0].index(name)]) for hit in re.finditer(call, text, re.M))


def _kotlin_case(text: str, name: str) -> bool:
    """A JUnit test of that name in the phone's tests, not in a comment; an ``@Ignore`` anywhere refuses its file."""
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)
    return "@Ignore" not in text and re.search(rf"@Test(?:\([^)]*\))?\s+fun (`?){re.escape(name)}\1\(", text) is not None


def _case_exists(proof: str) -> bool:
    path, _, name = proof.partition("::")
    file = REPO / path
    if not name or path.startswith("/") or ".." in path or not TEST_FILE.fullmatch(path) or not file.is_file():
        return False
    read = {".py": _python_case, ".kt": _kotlin_case}.get(file.suffix, _web_case)
    return read(file.read_text(encoding="utf-8"), name)


def _proof_problem(entry: dict, proof: str) -> str | None:
    parts = proof.split(" + ")
    if "diff" in parts and not entry.get("cell"):
        return "diff proves only a table cell"
    cases = [part for part in parts if part != "diff"]
    if "tooltip" in entry["item"].lower() and not cases:
        return "a tooltip needs a case"
    missing = [part for part in cases if not _case_exists(part)]
    return f"no such CI case: {missing}" if missing else None


def _contract_sections() -> dict[str, str]:
    """``{"5.1": its text}`` of the design contract, each section up to the next heading."""
    parts = re.split(r"^#{2,3} (\d+(?:\.\d+)?)\b", (REPO / "v2/design/CONTRACT.md").read_text(encoding="utf-8"), flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def _contract_problem(note: str) -> str | None:
    if re.search(r"CONTRACT\.md:\d", note):
        return "a line of CONTRACT.md moves: name the section and the rule"
    sections = _contract_sections()
    gone = [f"§{number} {rule}" for number, rule in CONTRACT_RULE.findall(note) if rule not in sections.get(number, "")]
    if gone or note.count("CONTRACT.md") != len(CONTRACT_RULE.findall(note)):
        return f"no such rule in CONTRACT.md: {gone or note}"
    return None


def _entry_problem(id_: str, entry: dict) -> str | None:
    state, note = entry["state"], entry["note"]
    if state not in (DEFECT_STATES if id_.startswith("VD") else STATES):
        return f"state {state!r}"
    if state == "pending":
        return None
    if not note.strip():
        return "no note"
    if why := _contract_problem(note):
        return why
    if state == "changed" and not (FILE_LINE.search(note) or CONTRACT_RULE.search(note) or AVO_DATE.search(note)):
        return "changed names no rule and no word of avo's with its date"
    if state == "left_out" and not AVO_DATE.search(note):
        return "left_out needs avo's words with their date"
    if state == "dead_in_v1" and not FILE_LINE.search(note):
        return "dead_in_v1 names no evidence"
    return None if state in NO_PROOF else _proof_problem(entry, entry["proof"])


def problems(ledger: dict) -> list[str]:
    """What is wrong with the ledger, one line each; empty when nothing is."""
    boards, out = ledger["boards"], []
    for board, part in boards.items():        # a misspelt key would hide what stands under it
        if set(part) != {"compared_at", "ids"} | ({"shell"} if board != "shell" else set()):
            out.append(f"{board} has the keys {sorted(part)}")
        out += [f"{board} {id_} has the keys {sorted(entry)}" for id_, entry in part["ids"].items()
                if set(entry) - {"cell"} != {"item", "state", "note", "proof"}]
    if out:
        return out
    if set(boards) - set(ledger["complete"]) == {"shell"}:
        out.append("every board is complete and shell is not")
    shared = boards["shell"]["ids"]
    for board, part in boards.items():
        for id_, entry in part["ids"].items():
            if why := _entry_problem(id_, entry):
                out.append(f"{board} {id_}: {why}")
        for id_ in part.get("shell", {}):
            if id_ not in shared:
                out.append(f"{board} uses {id_}, which the shell does not list")
    for board in ledger["complete"]:
        if board not in boards:
            out.append(f"complete names {board}, which is no board")
            continue
        part = boards[board]
        out += [f"{board} is complete with {id_} pending" for id_, entry in part["ids"].items()
                if entry["state"] == "pending"]
        if board not in V2_ONLY and not re.fullmatch(r"[0-9a-f]{40}", part["compared_at"]):
            out.append(f"{board} is complete without the v1 commit it was compared at")
        for id_, proof in part.get("shell", {}).items():
            entry = shared.get(id_)
            if entry is None:
                continue
            if entry["state"] == "pending":
                out.append(f"{board} is complete with shared {id_} pending")
            elif entry["state"] not in NO_PROOF and (why := _proof_problem(entry, proof)):
                out.append(f"{board} shared {id_}: {why}")
    return out


def test_the_ledger_has_no_problem():
    assert problems(_read()) == []


def test_every_v1_tab_has_a_part_in_the_ledger():
    tabs = {tab["key"] for tab in dashboard.TABS if tab["type"] == "tab"}
    assert set(_read()["boards"]) == tabs | {"shell"} | V2_ONLY      # the shell is no tab


# Which ids stand on which board, and which shared pieces it uses (``SH9abd``: only those letters of a split id). An id
# is added, moved, split or taken away only together with its line here, so none leaves a board unseen. One entry a
# line: every port edits its own.
IDS = {
    "shell": "SH1-24 VD1 VD5",
    "module_welcome": "WE1-10 VD2-4 KWE1-8",
    "module_watchlists": "WL1-20 VD6 KWL1-2",
    "module_news": "NE1-13",
    "module_earnings_radar": "ER1-13 KER1-2",
    "module_spx_gamma": "SP1-12",
    "module_oipd": "IP1-11",
    "module_financials": "FI1-22",
    "module_credit_report": "CR1-10",
    "module_comovement": "CO1-11",
    "module_value_chain": "VC1-7 VD9 KVC1-3",
    "module_relatedness": "RE1-8",
    "module_sector_rotation": "SR1-24",
    "module_asymmetric_growth": "AG1-12",
    "module_swing_potential": "SW1-12",
    "module_fundamentals": "FU1-12 VD7-8 KFU1-6",
    "module_sec_13f": "OF1-18",
    "module_leaps": "LE1-7",
    "module_settings": "SE1-16 VD11 KSE1-3",
    "module_vix": "VD10 KVX1",
    "module_portfolio": "KPF1-9",
    "module_lifecycle": "KLC1-3",
    "module_chart_setups": "KCS1-2",
}
USES = {
    "module_welcome": "SH6l SH9ab SH11 VD1",
    "module_watchlists": "SH9ace SH11 VD1 VD5",
    "module_news": "SH6k SH9ab SH10-12 SH16",
    "module_earnings_radar": "SH6m SH9abc SH10-12 SH13abcd SH14-15",
    "module_spx_gamma": "SH6c SH9ab SH10-11",
    "module_oipd": "SH6j SH9ab SH10-16",
    "module_financials": "SH6d SH9ab SH10-16",
    "module_credit_report": "SH9a SH11",
    "module_comovement": "SH6h SH9ab SH10-16",
    "module_value_chain": "SH6i SH9ab SH10-16 VD1 VD5",
    "module_relatedness": "SH9ab SH10-12 SH13abce SH14-16",
    "module_sector_rotation": "SH6b SH9ab SH10-12",
    "module_asymmetric_growth": "SH6e SH9abd SH10-15",
    "module_swing_potential": "SH6f SH9abd SH10-15",
    "module_fundamentals": "SH6g SH9abd SH10-15 VD1 VD5",
    "module_sec_13f": "SH6a SH9ac SH10-12 SH13abcd SH14-15",
    "module_leaps": "SH9ac SH11-12",
    "module_settings": "SH9ab SH10-11 SH16 VD1",
    "module_vix": "VD1",
    "module_portfolio": "SH9ab VD1",
    "module_lifecycle": "SH9abd SH10-15",
    "module_chart_setups": "SH9abd SH10-15",
}
# The items that name a tooltip, so a case has to show it.
TOOLTIPS = "AG12 CO8 ER6abcdefghijklmnopqrstuvwx ER13 FI13 FI15 FU5 FU8 OF2h SH8d SR4e SR5 SR15 SR22-23 WL4-5"
# The items whose text the v1 to v2 comparison can read in a table cell, so ``diff`` may prove them.
CELLS = "SH18a WL3 WL7 ER6abcdefghijklmnopqrstuvwx ER13 FI5 CR2 CR9 RE5 SR5 AG8 FU12 OF2abcdefg OF5 SE2"
# The last letter of every id that is split.
SPLIT = {
    "SH3": "d",
    "SH6": "m",
    "SH8": "e",
    "SH9": "e",
    "SH12": "e",
    "SH13": "e",
    "SH14": "e",
    "SH17": "e",
    "SH18": "f",
    "NE2": "d",
    "ER3": "f",
    "ER6": "y",
    "ER9": "b",
    "ER10": "d",
    "ER11": "b",
    "ER12": "c",
    "SP1": "b",
    "SP2": "c",
    "SP8": "h",
    "SP10": "e",
    "SP11": "j",
    "FI1": "e",
    "FI9": "b",
    "CO2": "e",
    "SR4": "f",
    "SR5": "m",
    "SR7": "g",
    "OF1": "c",
    "OF2": "h",
    "OF8": "f",
    "OF9": "f",
    "SE1": "h",
}


def _wanted(spans: str) -> list[str]:
    out = []
    for span in spans.split():
        prefix, first, last, letters = re.fullmatch(r"([A-Z]+)(\d+)(?:-(\d+))?([a-z]*)", span).groups()
        for id_ in (f"{prefix}{number}" for number in range(int(first), int(last or first) + 1)):
            every = [chr(n) for n in range(ord("a"), ord(SPLIT[id_]) + 1)] if id_ in SPLIT else [""]
            out += [id_ + letter for letter in letters or every]
    return sorted(out)


def test_every_board_holds_its_own_ids_and_none_is_dropped():
    boards = _read()["boards"]
    assert {board: sorted(part["ids"]) for board, part in boards.items()} == {
        board: _wanted(spans) for board, spans in IDS.items()}


def test_no_board_lost_a_shared_piece():
    assert {board: sorted(part["shell"]) for board, part in _read()["boards"].items() if board != "shell"} == {
        board: _wanted(spans) for board, spans in USES.items()}


def test_no_item_lost_its_tooltip():
    assert sorted(id_ for part in _read()["boards"].values() for id_, entry in part["ids"].items()
                  if "tooltip" in entry["item"].lower()) == _wanted(TOOLTIPS)


def test_only_the_listed_items_are_a_table_cell():
    assert sorted(id_ for part in _read()["boards"].values() for id_, entry in part["ids"].items()
                  if entry.get("cell")) == _wanted(CELLS)


CASE = "v2/tests/test_v2_ledger.py::test_the_ledger_has_no_problem"
WEB_CASE = "v2/web/tests/valuechain.spec.ts::a click on an evidence row marks it"


def _small() -> dict:
    """A ledger with one complete board that has nothing wrong."""
    def entry(state, note, proof="", **more):
        return {"item": "a thing", "state": state, "note": note, "proof": proof, **more}
    return {"complete": ["b"], "boards": {
        "shell": {"compared_at": "", "ids": {"SH1": entry("same", "as v1", CASE), "SH2": entry("pending", "")}},
        "b": {"compared_at": "0" * 40, "shell": {"SH1": WEB_CASE}, "ids": {
            "AA1": entry("same", "as v1", "diff", cell=True),
            "AA2": entry("changed", 'v2/design/CONTRACT.md §11 "One table, one period"', WEB_CASE),
            "AA3": entry("left_out", "avo 22 Dec 2026: \"kalsin\""),
            "AA4": entry("dead_in_v1", "app/dashboard.py:9", CASE),
            "VD1": entry("fixed", "label centred", CASE),
            "VD2": entry("not a defect", "only the full-page shot"),
        }},
        "open": {"compared_at": "", "shell": {}, "ids": {"AA5": entry("pending", "")}}}}


def test_a_complete_board_with_every_mark_in_place_passes():
    assert problems(_small()) == []
    # A phone test is a proof too; one in a comment, ignored or without its mark is not.
    for line in ("    @Test fun aB() = runTest {", "    @Test\n    fun aB() {", "    @Test(timeout = 5) fun aB() {", "    @Test fun `aB`() {"):
        assert _kotlin_case(line, "aB"), line
    for line in ("    fun aB() {", "    @Test fun aBc() {", "    // @Test fun aB() {", "    /* @Test fun aB() { */", "    @Ignore @Test fun aB() {"):
        assert not _kotlin_case(line, "aB"), line


@pytest.mark.parametrize("id_, change, said", [
    ("AA1", {"state": "pending"}, "b is complete with AA1 pending"),
    ("AA1", {"state": "done"}, "state 'done'"),
    ("AA1", {"state": "fixed"}, "state 'fixed'"),
    ("VD1", {"state": "same"}, "state 'same'"),
    ("AA1", {"note": " "}, "no note"),
    ("AA1", {"proof": ""}, "no such CI case"),
    ("AA1", {"cell": False}, "diff proves only a table cell"),
    ("AA1", {"item": "a column with its tooltip"}, "a tooltip needs a case"),
    ("AA2", {"note": "looks better"}, "changed names no rule"),
    ("AA2", {"note": "v2/design/CONTRACT.md:442"}, "a line of CONTRACT.md moves"),
    ("AA2", {"note": 'v2/design/CONTRACT.md §11 "No such rule"'}, "no such rule in CONTRACT.md"),
    ("AA2", {"proof": "v2/web/tests/valuechain.spec.ts::no such title"}, "no such CI case"),
    ("AA2", {"proof": "v2/README.md::Decisions"}, "no such CI case"),
    ("AA3", {"note": "not needed"}, "left_out needs avo's words"),
    ("AA4", {"note": "it is dead"}, "dead_in_v1 names no evidence"),
    ("VD1", {"proof": "v2/tests/test_v2_ledger.py::_small"}, "no such CI case"),
    ("VD1", {"proof": f"{REPO}/{CASE}"}, "no such CI case"),
    ("AA4", {"note": "seen at 12.30:45"}, "dead_in_v1 names no evidence"),
])
def test_one_bad_mark_is_named(id_, change, said):
    ledger = _small()
    ledger["boards"]["b"]["ids"][id_].update(change)
    found = problems(ledger)
    assert len(found) == 1 and said in found[0], found


@pytest.mark.parametrize("change, said", [
    ({"compared_at": ""}, "without the v1 commit"),
    ({"shell": {"SH1": ""}}, "shared SH1: no such CI case"),
    ({"shell": {"SH2": CASE}}, "shared SH2 pending"),
    ({"shell": {"SH3": CASE}}, "which the shell does not list"),
])
def test_a_complete_board_needs_its_commit_and_its_shared_pieces(change, said):
    ledger = _small()
    ledger["boards"]["b"].update(change)
    found = problems(ledger)
    assert len(found) == 1 and said in found[0], found


@pytest.mark.parametrize("source, there", [
    ("def test_x():\n    pass\n", True),
    ("class TestA:\n    def test_x(self):\n        pass\n", True),
    ("@pytest.mark.skipif(True, reason='')\ndef test_x():\n    pass\n", False),
    ("@pytest.mark.xfail\ndef test_x():\n    pass\n", False),
    ("pytestmark = pytest.mark.skip\ndef test_x():\n    pass\n", False),
    ("# def test_x():\n", False),
    ("needs = pytest.mark.skipif(True, reason='')\n@needs\ndef test_x():\n    pass\n", False),
    ("def test_x():\n    pytest.skip('later')\n", False),
    ("redis = pytest.importorskip('redis')\ndef test_x():\n    pass\n", True),
    ("pytestmark = pytest.mark.skipif(not os.getenv('A'), reason='')\ndef test_x():\n    pass\n", True),
    ("class TestA:\n    pytestmark = pytest.mark.skip\n    def test_x(self):\n        pass\n", False),
    ("class Helper:\n    def test_x(self):\n        pass\n", False),
    ("@pytest.mark.live\ndef test_x():\n    pass\n", False),
    ("pytestmark = []\npytestmark += [pytest.mark.skip]\ndef test_x():\n    pass\n", False),
    ("pytestmark: list = [pytest.mark.skip]\ndef test_x():\n    pass\n", False),
    ("pytestmark = []\npytestmark += [pytest.mark.e2e]\ndef test_x():\n    pass\n", True),
    ("@pytest.mark.skipif(1, reason='')\ndef test_x():\n    pass\n", False),
    ("@pytest.mark.skipif(condition=True, reason='')\ndef test_x():\n    pass\n", False),
    ("class TestA:\n    @unittest.skipIf(True, '')\n    def test_x(self):\n        pass\n", False),
    ("class TestA:\n    @unittest.skipUnless(False, '')\n    def test_x(self):\n        pass\n", False),
    ("class TestA:\n    @unittest.skipIf(os.name == 'nt', '')\n    def test_x(self):\n        pass\n", True),
    ("__test__ = False\ndef test_x():\n    pass\n", False),
    ("class TestA:\n    __test__ = False\n    def test_x(self):\n        pass\n", False),
    ("class TestA:\n    __test__ = True\n    def test_x(self):\n        pass\n", True),
    ("pytest.skip('later', allow_module_level=True)\ndef test_x():\n    pass\n", False),
    ("if os.name == 'nt':\n    pytest.skip('', allow_module_level=True)\ndef test_x():\n    pass\n", True),
])
def test_a_skipped_or_commented_python_case_proves_nothing(source, there):
    assert _python_case(source, "test_x") is there


@pytest.mark.parametrize("source, there", [
    ("test('a b', async () => {", True),
    ("  it.each([1])('a b', () => {", True),
    ("test.skip('a b', async () => {", False),
    ("test.fail('a b', async () => {", False),
    ("describe('a b', () => {", False),
    ("// test('a b', async () => {", False),
    (" * test('a b', async () => {", False),
    ("/* old\n test('a b', async () => {\n*/", False),
    ("localStorage.setItem('a b', 1)", False),
    ("describe.only('a b', () => {", False),
    ("xit('a b', () => {", False),
    ("it.skip.each([1])('a b', () => {", False),
    ("test(\n  'a b',\n  async () => {", True),
    ("it.each(['http://x'])('a b', () => {", True),
    ("describe.skip('c', () => {\n  test('a b', () => {\n  })\n})", False),
    ("describe.skip('c', () => {\n  test('d', () => {\n  })\n})\ntest('a b', () => {", True),
    ("describe.skip('c', () => { test('a b', () => {}) })", False),
    ("describe.skip('c', () => { // off (#1)\n  test('a b', () => {\n  })\n})", False),
    ("test.describe.serial.skip('c', () => {\n  test('a b', () => {\n  })\n})", False),
    ("describe.skip('c', () => { test('d', () => {}) })\ntest('a b', () => {\n})", True),
    ("describe.skip('c', () => {\n  test('a b', () => {\n  })\n}, 100)", False),
    ("describe.skip('c', () => {\n  test('d', () => {\n  })\n}, 100)\ntest('a b', () => {\n})", True),
    ("describe.skip(\n  'c',\n  () => {\n    test('a b', () => {\n    })\n  },\n)", False),
    ("test.skip()\ntest('a b', async () => {\n})", False),
    ("test('a b', async () => {\n  test.skip()\n})", False),
    ("test('a b', async () => {\n  test.skip(true, 'later')\n})", False),
    ("test('a b', async ({ isMobile }) => {\n  test.skip(isMobile, 'desktop only')\n})", True),
    ("test.skip('d', async () => {\n})\ntest('a b', async () => {\n})", True),
    ("// test.skip()\ntest('a b', async () => {\n})", True),
])
def test_a_skipped_or_commented_web_case_proves_nothing(source, there):
    assert _web_case(source, "a b") is there


@pytest.mark.parametrize("change, said", [
    (lambda b: b["b"].update(shel=b["b"].pop("shell")), "b has the keys"),
    (lambda b: b["b"]["ids"]["AA1"].update(sell=True), "b AA1 has the keys"),
    (lambda b: b.pop("open"), "every board is complete and shell is not"),
])
def test_nothing_hides_under_a_wrong_key_or_in_the_shell(change, said):
    ledger = _small()
    change(ledger["boards"])
    found = problems(ledger)
    assert len(found) == 1 and said in found[0], found


def test_an_open_board_may_hold_pending_ids_but_no_empty_mark():
    ledger = _small()
    ledger["complete"] = []
    ledger["boards"]["b"]["ids"]["AA1"]["state"] = "pending"
    assert problems(ledger) == []
    ledger["boards"]["b"]["ids"]["AA2"]["proof"] = ""
    assert len(problems(ledger)) == 1
