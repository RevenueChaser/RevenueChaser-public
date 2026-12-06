"""UW's institution map as frozen Parquet (F31), written the way the gone ``uw/institutions`` typed a snapshot:
one ``institution`` row per CIK (ten digits, tags sorted) and one ``succession`` row per predecessor and successor
pair from both sides UW named. Invented rows only."""
from __future__ import annotations

from datetime import date

from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.ownership import uw_frozen


def _cik(value) -> str | None:
    digits = "".join(c for c in str(value or "") if c.isdigit())
    return digits.zfill(10) if digits else None


def _day(value) -> date | None:
    return date.fromisoformat(str(value)[:10]) if value else None


def _party(value) -> tuple[str | None, str | None, date | None]:
    if isinstance(value, dict):
        return _cik(value.get("cik")), value.get("name"), _day(value.get("effective_report_date"))
    return (_cik(value), None, None) if value else (None, None, None)


def write_snapshot(day: date, items: list[dict], run_id: str = "fixture") -> None:
    """``items`` as UW's ``/institutions`` gave them (``cik``, ``name``, ``tags``, ``succession``...)."""
    meta = {"source_as_of": day, "fetched_at": 0.0, "run_id": run_id}
    rows, pairs = [], {}
    for item in items:
        cik = _cik(item.get("cik"))
        succession = item.get("succession") or {}
        by_cik, _n, by_date = _party(succession.get("succeeded_by"))
        holder, _hn, _hd = _party(succession.get("current_holder"))
        rows.append({"snapshot_date": day, "cik": cik, "name": item.get("name"), "short_name": item.get("short_name"),
                     "tags": sorted(set(item.get("tags") or [])), "is_hedge_fund": item.get("is_hedge_fund"),
                     "report_date": _day(item.get("date")), "filing_date": _day(item.get("filing_date")),
                     "total_value": float(item["total_value"]) if item.get("total_value") else None,
                     "share_value": float(item["share_value"]) if item.get("share_value") else None,
                     "succeeded_by_cik": by_cik, "succeeded_by_report_date": by_date, "current_holder_cik": holder,
                     **meta})
        for entry in succession.get("predecessors") or []:
            pre, pre_name, when = _party(entry)
            if pre and pre != cik:
                pairs[(pre, cik, when)] = (pre_name, item.get("name"), "predecessors")
        if by_cik and by_cik != cik:
            key = (cik, by_cik, by_date)
            held = pairs.get(key)
            pairs[key] = (item.get("name"), None, "both" if held else "succeeded_by")
    succ = [{"snapshot_date": day, "predecessor_cik": p, "successor_cik": s, "effective_report_date": w,
             "predecessor_name": pn, "successor_name": sn, "origin": o, **meta}
            for (p, s, w), (pn, sn, o) in sorted(pairs.items(),
                                                 key=lambda kv: (kv[0][0], kv[0][1], kv[0][2] or date.min))]
    con = base.scratch_con()
    try:
        for table, schema, data in ((uw_frozen.TABLE, uw_frozen.SCHEMA, rows),
                                    (uw_frozen.SUCCESSION_TABLE, uw_frozen.SUCCESSION_SCHEMA, succ)):
            base.rows_table(con, "rows", schema, data)
            base.write_parquet(con, "SELECT * FROM rows",
                               uw_frozen.parquet_dir(table) / f"date={day.isoformat()}" / "part-0.parquet")
            con.execute("DROP TABLE rows")
    finally:
        con.close()
