"""The served files and the control lines of the Settings page as data, for v2 (web and phone).

What v1 draws in ``control_render`` (Serving builds, one section a served file, Board files, the IBKR gateway, the
stock filters, coverage, open problems and the last runs), in v1's own words, built from the same model
(``control.build``) in the pass that already builds the Data flow (``report.settings_extras``). Nothing here reads a
store, walks a folder or names the gateway's login address: ``test_v2_parts.py`` holds each text against v1's page.
"""
from __future__ import annotations

from datetime import datetime, timezone

from revenuechaser.module_settings import control
from revenuechaser.module_settings.control_render import INPUT_ROLES, _file_words, _size, _walked, _when
from revenuechaser.rcdata.needs import screen


def _build(b: dict) -> dict:
    """One line of Serving builds (``control_render._build_row``)."""
    files, differs = b.get("files"), b.get("differs") or 0
    changed = "not checked" if b.get("changed") is None else f'{control.count(b["changed"])} changed'
    return {"file": f'{b.get("kind") or ""}.duckdb',
            "mode": "on the live file" if b.get("mode") == "live" else "built whole",
            "mode_note": None if b.get("mode") else "no mode on record",
            "built": _when(b.get("built_at")),
            "parquet": "no manifest yet" if files is None else f"{control.count(files)} files · {changed}",
            "audit": "no round yet" if b.get("audited_at") is None else f'{control.count(b.get("audited"))} keys',
            "audit_found": None if b.get("audited_at") is None else
            (f"{control.count(differs)} differ" if differs else "all ok"),
            "audit_at": None if b.get("audited_at") is None else _when(b["audited_at"]),
            "differs": bool(differs), "owed": control.count(b["owed"]) if b.get("owed") else None}


def _builds(rows: list[dict]) -> dict:
    live = sum(1 for b in rows if b.get("mode") == "live")
    owed = sum(int(b.get("owed") or 0) for b in rows)
    return {"live": f"{control.count(live)} of {len(rows)} files built on a copy of the live one",
            "owed": f"{control.count(owed)} key(s) owed a rebuild" if owed else "nothing owed",
            "rows": [_build(b) for b in rows]}


def _folder(store: dict, dataset: str, label: str, walked) -> str:
    """The raw or Parquet folder's count (``control_render._jrows``)."""
    fo = (store.get(dataset) or {}).get(label) or {}
    if walked is None:
        return "not walked yet"
    if fo.get("files") is None:
        return "no folder yet"
    if not fo["files"] and fo.get("capped"):
        return "not counted"
    return f'{fo["files"]:,}{"+" if fo.get("capped") else ""} files · {_size(fo.get("bytes"))}'


def _provider(pid: str) -> str:
    return screen.PROVIDERS[pid].name if pid in screen.PROVIDERS else pid


def _step(d: dict, f: dict, store: dict) -> dict:
    """One build step of a file's journey."""
    return {"step": d["step"], "label": d["label"], "dataset": d["dataset"],
            "state": "hand-run" if d["attended"] else "built" if d["checked_on"] else "tested",
            "role": d["role"], "role_words": control.ROLE_WORDS.get(d["role"], d["role"]),
            "cadence": d["cadence"] or "", "next": d.get("next_words") or "", "limits": d.get("limits"),
            "checked": control.day_words(d["checked_on"]), "source_as_of": control.day_words(d["source_as_of"]),
            "sources": [_provider(p) for p in d["providers"]],
            "from": [{"step": o["step"], "dataset": o["dataset"]} for o in f["datasets"]
                     if o is not d and o["role"] in INPUT_ROLES] if d["role"] == "build" else [],
            "tables": [t["name"] for t in f["tables"] if d["dataset"] in t["writers"]],
            "raw": _folder(store, d["dataset"], "raw", f.get("walked_at")),
            "parquet": _folder(store, d["dataset"], "parquet", f.get("walked_at"))}


def _readers(f: dict) -> dict:
    """Which boards read the file, through which tables, and the board files they write and read
    (``control_render._btree``)."""
    by_board: dict[str, list] = {}
    for t in f["tables"]:
        for r in t["readers"]:
            by_board.setdefault(r["key"], []).append((t["name"], r))
    _files, own, reads = control.board_files()
    mine, also = dict(own), {}
    for board, name in reads:
        also.setdefault(board, []).append(name)
    out = []
    for group, tabs in control.BOARD_MENU:
        for key, label in tabs:
            hits = by_board.get(key)
            if not hits:
                continue
            label = control.PLAIN_LABELS.get(key, label)
            out.append({"group": group, "board": label, "tables": list(dict.fromkeys(t for t, _ in hits)),
                        "needs": list(dict.fromkeys(n for _, r in hits for n in r["needs"])),
                        "planned": not hits[0][1]["declared"], "writes": mine.get(label),
                        "also_reads": also.get(label, [])})
    total = sum(len(tabs) for _, tabs in control.BOARD_MENU)
    return {"line": f"{len(out)} of {total} boards read it", "boards": out}


def _samples(f: dict) -> list[dict]:
    """The example blocks without their rows: the page reads those from ``/api/settings/sample/<table>``."""
    out: dict[str, dict] = {}
    for d in f["datasets"]:
        for s in d["samples"]:
            if not s.get("table") or s["table"] in out:
                continue
            pv = list(s.get("pv") or [])
            out[s["table"]] = {"table": s["table"], "built": bool(s.get("built")), "notes": list(s.get("notes") or ()),
                               "columns": [{"name": c.get("name"), "type": str(c.get("type")).lower(),
                                            "from": control.PV_LABELS.get(pv[i], pv[i]) if i < len(pv) and pv[i] else None}
                                           for i, c in enumerate(s.get("columns") or [])]}
    return list(out.values())


def _tables(tables: list[dict]) -> list[dict]:
    return [{"name": t["name"], "columns": [[c, str(ty).lower()] for c, ty in t["columns"]]} for t in tables]


def _file(f: dict, store: dict, now: datetime | None) -> dict:
    return {"name": f["name"], "words": _file_words(f).replace("🦆 ", ""), "path": f.get("path") or f["name"],
            "roots": {k: f["roots"].get(k, "") for k in ("raw", "parquet", "ssd")},
            "walked": _walked(f.get("walked_at"), now), "steps": [_step(d, f, store) for d in f["datasets"]],
            "tables": _tables(f["tables"]), "readers": _readers(f), "samples": _samples(f)}


def _board_file(c: dict) -> dict:
    """One board's own file (``control_render._board_panel``)."""
    if c["bytes"] is None:
        disk = "not on the disk yet"
    else:
        when = datetime.fromtimestamp(c["written_at"], timezone.utc).astimezone(control.LOCAL)
        disk = f'{_size(c["bytes"])} · written {when.day} {when.strftime("%b %H:%M")}'
    n = len(c["tables"])
    return {"name": c["name"], "path": f'.store/{c["path"]}', "also": list(c["readers"]), "tables": _tables(c["tables"]),
            "words": f'{"written by " + c["owner"] if c["owner"] else "written by a job, not a board"} · '
                     f'{n} table{"" if n == 1 else "s"} · {disk}'}


def _now(view: dict) -> datetime | None:
    """The moment the model was built at: an age stands beside the time the page says it was read."""
    return datetime.fromisoformat(view["read_at_iso"]) if view.get("read_at_iso") else None


def files_part(view: dict) -> dict:
    """The Database page: Serving builds, the served files, the board files."""
    store, cards = view.get("storage") or {}, view.get("board_cards") or []
    return {"read_at": view.get("read_at_iso"), "builds": _builds(view.get("builds") or []),
            "files": [_file(f, store, _now(view)) for f in view["files"]],
            "board_files": {"line": f'{len(cards)} files, {sum(1 for c in cards if c["bytes"] is not None)} on the disk',
                            "files": [_board_file(c) for c in cards]}}


def _health(d: dict) -> dict:
    """One dataset's coverage against its target, its open problems and its last three runs."""
    c = d["coverage"]
    return {"dataset": d["dataset"],
            "coverage": {k: c[k] for k in ("share", "target", "text")} | {"ok": None if c["cls"] == "s-none" else c["cls"] == "s-ok"} if c else None,
            "open": d["issues_open"],
            "issues": [{"kind": i.get("kind"), "detail": i.get("detail") or "", "key": i.get("key") or "",
                        "since": control.day_words(i.get("found_on"))} for i in d["issues"]],
            "runs": [{"when": r.get("checked_on"), "result": r.get("result"), "as_of": r.get("source_as_of"),
                      "rows": f'+{control.count(r.get("added"))} / −{control.count(r.get("removed"))}',
                      "calls": control.count(r.get("calls")), "note": r.get("note")} for r in d["recent"]]}


def control_part(view: dict) -> dict:
    """Under the Fetch/Health frame: the gateway, the stock filters, the folder counts' age, and for each file its
    coverage, problems and runs, and the reads that failed (v1's "Some queries failed")."""
    g = view.get("gateway") or {}
    return {"read_at": view.get("read_at_iso"), "errors": view.get("read_errors") or [],
            "gateway": {"state": g.get("n") or "unknown", "ok": g.get("cls") == "ok",
                        "words": (g.get("label") or "").replace("IBKR gateway · ", ""),
                        "login": bool(g.get("login"))},
            "filters": [{"name": r["name"], "label": r["label"], "on": r.get("on"),
                         "words": f'hides {int(r.get("hides") or 0)} today'
                                  + (" · takes effect at the next run" if r.get("next_run") else "")}
                        for r in view.get("stock_filter") or []],
            "walked": _walked(next((f.get("walked_at") for f in view["files"]), None), _now(view)),
            "files": [{"name": f["name"], "open": sum(d["issues_open"] for d in f["datasets"]),
                       "datasets": [_health(d) for d in f["datasets"]]} for f in view["files"]]}
