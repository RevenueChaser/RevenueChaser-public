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

import json
import re
from collections import defaultdict
from pathlib import Path

import pytest

from revenuechaser.app import dashboard

REPO = Path(__file__).resolve().parents[2]
ID = re.compile(r"([A-Z]{2,3})([1-9]\d*)([a-z]?)")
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


def _case_exists(proof: str) -> bool:
    path, _, name = proof.partition("::")
    file = REPO / path
    if not name or ".." in path or not TEST_FILE.fullmatch(path) or not file.is_file():
        return False
    text = file.read_text(encoding="utf-8")
    if path.endswith(".py"):
        return re.search(rf"^\s*(?:async )?def {re.escape(name)}\(", text, re.M) is not None and name.startswith("test_")
    # The title is the first argument of the call; a skipped case and a describe block prove nothing.
    return re.search(rf"(?<!skip)(?<!fixme)(?<!todo)(?<!describe)\(\s*(['\"`]){re.escape(name)}\1\s*,", text) is not None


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


def test_an_id_is_in_one_place_and_none_is_dropped():
    """The numbers of a prefix run from 1 without a hole, and so do the letters of a split id."""
    ids = [id_ for part in _read()["boards"].values() for id_ in part["ids"]]
    assert len(ids) == len(set(ids))
    split = defaultdict(lambda: defaultdict(list))
    for id_ in ids:
        prefix, number, letter = ID.fullmatch(id_).groups()
        split[prefix][int(number)].append(letter)
    for prefix, numbers in split.items():
        assert sorted(numbers) == list(range(1, len(numbers) + 1)), prefix
        for number, letters in numbers.items():
            assert letters == [""] or sorted(letters) == [chr(97 + n) for n in range(len(letters))], (prefix, number)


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


def test_an_open_board_may_hold_pending_ids_but_no_empty_mark():
    ledger = _small()
    ledger["complete"] = []
    ledger["boards"]["b"]["ids"]["AA1"]["state"] = "pending"
    assert problems(ledger) == []
    ledger["boards"]["b"]["ids"]["AA2"]["proof"] = ""
    assert len(problems(ledger)) == 1
