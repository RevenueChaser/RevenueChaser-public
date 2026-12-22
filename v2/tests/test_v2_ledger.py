"""`v2/ledger.json`: nobody can call a v2 board complete while an item of its v1 page is still open.

Every item has an id that never disappears, and one state:

- ``pending``: not looked at yet, or a known gap. Always allowed, so CI is not red for a gap we know.
- ``same``: v2 shows it as v1 does. ``changed``: it looks different; the note names the rule (``file.md:12``) or avo's
  words with their date (``avo 22 Dec 2026``).
- ``left_out``: not moved; the note carries avo's words with their date.
- ``dead_in_v1``: v1 shows it without a source; the note names the evidence (``file.py:12``), v2 keeps the place.
- ``fixed`` / ``not a defect``: only for a VD id, a defect of the v2 screen itself, which is never ``same``.

An id that is not pending says why in ``note`` and what covers it in ``proof``: a CI case as
``path/of/test_file.py::case name`` (a TypeScript title as it is written in the source), or ``diff`` for the v1 to v2
comparison of cell texts, only where ``cell`` is true. Several are joined with `` + ``; a tooltip is not a cell text, so
it needs a case. ``left_out`` and ``not a defect`` need no proof: there is nothing on the screen to test.

A board in ``complete`` has no pending id, names in ``compared_at`` the v1 commit it was compared at, and gives for each
shared piece it uses (``shell``: banner, help, watch menu, filters) the proof on that board, because a piece that works
on one board says nothing about the next one. Ids starting with K are what only v2 has and a port must not drop.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from revenuechaser.app import dashboard

REPO = Path(__file__).resolve().parents[2]
STATES = {"pending", "same", "changed", "left_out", "dead_in_v1"}
DEFECT_STATES = {"pending", "fixed", "not a defect"}
NO_PROOF = {"left_out", "not a defect"}
FILE_LINE = re.compile(r"[\w/.-]+\.\w+:\d+")
AVO_DATE = re.compile(r"\bavo,? \d{1,2} [A-Z][a-z]{2} 20\d\d\b")
TEST_FILE = re.compile(r"(?:.*/)?(?:test_\w+\.py|[\w.-]+\.(?:test|spec)\.tsx?)")


def _once(pairs):
    keys = [key for key, _ in pairs]
    assert len(keys) == len(set(keys)), f"written twice: {sorted({k for k in keys if keys.count(k) > 1})}"
    return dict(pairs)


def _read() -> dict:
    return json.loads((REPO / "v2" / "ledger.json").read_text(encoding="utf-8"), object_pairs_hook=_once)


def _runs(marks) -> bool:
    return not any(word in ast.unparse(mark) for mark in marks for word in ("skip", "xfail"))


def _python_case(text: str, name: str) -> bool:
    """A test function of that name, with no skip or xfail on it, on its class or on its module."""
    tree = ast.parse(text)
    module_marks = [node for node in tree.body if isinstance(node, ast.Assign) and "pytestmark" in ast.unparse(node)]
    scopes = [(tree.body, module_marks)] + [(node.body, module_marks + node.decorator_list) for node in tree.body
                                            if isinstance(node, ast.ClassDef)]
    return name.startswith("test_") and any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
        and _runs(marks + node.decorator_list) for body, marks in scopes for node in body)


def _web_case(text: str, name: str) -> bool:
    """The title as the first argument of a call; a skipped case, a describe block or a comment proves nothing."""
    call = rf"(?<!skip)(?<!fixme)(?<!todo)(?<!fail)(?<!fails)(?<!describe)\(\s*(['\"`]){re.escape(name)}\1\s*,"
    return any(not re.search(r"//|/\*|^\s*\*", text[text.rfind("\n", 0, hit.start()) + 1:hit.start()])
               for hit in re.finditer(call, text))


def _case_exists(proof: str) -> bool:
    path, _, name = proof.partition("::")
    file = REPO / path
    if not name or ".." in path or not TEST_FILE.fullmatch(path) or not file.is_file():
        return False
    return (_python_case if path.endswith(".py") else _web_case)(file.read_text(encoding="utf-8"), name)


def _proof_problem(entry: dict, proof: str) -> str | None:
    parts = proof.split(" + ")
    if "diff" in parts and not entry.get("cell"):
        return "diff proves only a table cell"
    cases = [part for part in parts if part != "diff"]
    if "tooltip" in entry["item"] and not cases:
        return "a tooltip needs a case"
    missing = [part for part in cases if not _case_exists(part)]
    return f"no such CI case: {missing}" if missing else None


def _entry_problem(id_: str, entry: dict) -> str | None:
    state, note = entry["state"], entry["note"]
    if state not in (DEFECT_STATES if id_.startswith("VD") else STATES):
        return f"state {state!r}"
    if state == "pending":
        return None
    if not note.strip():
        return "no note"
    if state == "changed" and not (FILE_LINE.search(note) or AVO_DATE.search(note)):
        return "changed names no rule and no word of avo's with its date"
    if state == "left_out" and not AVO_DATE.search(note):
        return "left_out needs avo's words with their date"
    if state == "dead_in_v1" and not FILE_LINE.search(note):
        return "dead_in_v1 names no evidence"
    return None if state in NO_PROOF else _proof_problem(entry, entry["proof"])


def problems(ledger: dict) -> list[str]:
    """What is wrong with the ledger, one line each; empty when nothing is."""
    boards, out = ledger["boards"], []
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
        if not re.fullmatch(r"[0-9a-f]{40}", part["compared_at"]):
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
    # The shell is no tab, and VIX is a board only v2 has.
    assert set(_read()["boards"]) == tabs | {"shell", "module_vix"}


# The last number of every prefix, and the last letter of every id that is split. An id is added, split or taken away
# only together with its line here, so none drops out of the ledger unseen.
LAST = {"SH": 24, "WE": 10, "WL": 20, "NE": 10, "ER": 12, "SP": 12, "IP": 10, "FI": 9, "CR": 8, "CO": 11, "VC": 7,
        "RE": 8, "SR": 17, "AG": 11, "SW": 12, "FU": 12, "OF": 15, "LE": 7, "SE": 16, "VD": 11,
        "KWE": 8, "KWL": 2, "KVC": 3, "KFU": 6, "KSE": 3, "KVX": 1}
SPLIT = {"SH3": "d", "SH6": "m", "SH8": "e", "SH9": "e", "SH12": "e", "SH13": "e", "SH14": "e", "SH17": "e",
         "SH18": "f", "NE2": "d", "ER3": "f", "ER6": "y", "ER10": "d", "SP2": "c", "SP8": "h", "SP10": "e",
         "SP11": "j", "CO2": "e", "SR4": "f", "SR5": "m", "SR7": "g", "OF1": "c", "OF2": "h", "OF8": "f",
         "OF9": "f", "SE1": "h"}


def test_every_id_is_there_once_and_none_is_dropped():
    wanted = []
    for prefix, last in LAST.items():
        for id_ in (f"{prefix}{number}" for number in range(1, last + 1)):
            wanted += [id_ + chr(n) for n in range(ord("a"), ord(SPLIT[id_]) + 1)] if id_ in SPLIT else [id_]
    assert sorted(id_ for part in _read()["boards"].values() for id_ in part["ids"]) == sorted(wanted)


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
            "AA2": entry("changed", "CONTRACT.md:442", WEB_CASE),
            "AA3": entry("left_out", "avo 22 Dec 2026: \"kalsin\""),
            "AA4": entry("dead_in_v1", "app/dashboard.py:9", CASE),
            "VD1": entry("fixed", "label centred", CASE),
            "VD2": entry("not a defect", "only the full-page shot"),
        }}}}


def test_a_complete_board_with_every_mark_in_place_passes():
    assert problems(_small()) == []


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
    ("AA2", {"proof": "v2/web/tests/valuechain.spec.ts::no such title"}, "no such CI case"),
    ("AA2", {"proof": "v2/README.md::Decisions"}, "no such CI case"),
    ("AA3", {"note": "not needed"}, "left_out needs avo's words"),
    ("AA4", {"note": "it is dead"}, "dead_in_v1 names no evidence"),
    ("VD1", {"proof": "v2/tests/test_v2_ledger.py::_small"}, "no such CI case"),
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
])
def test_a_skipped_or_commented_web_case_proves_nothing(source, there):
    assert _web_case(source, "a b") is there


def test_an_open_board_may_hold_pending_ids_but_no_empty_mark():
    ledger = _small()
    ledger["complete"] = []
    ledger["boards"]["b"]["ids"]["AA1"]["state"] = "pending"
    assert problems(ledger) == []
    ledger["boards"]["b"]["ids"]["AA2"]["proof"] = ""
    assert len(problems(ledger)) == 1
