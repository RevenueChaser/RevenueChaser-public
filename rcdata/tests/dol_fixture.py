"""The Department of Labor's page and LCA workbooks, invented, in the live files' shape (22 Dec 2026)."""
from __future__ import annotations

import io

HEADS = ("CASE_NUMBER", "CASE_STATUS", "DECISION_DATE", "VISA_CLASS", "EMPLOYER_NAME", "EMPLOYER_FEIN")
#: Two of Alphabet's cases and one of Walmart's; the rest of the rows must not count.
CASES = (("Certified", "H-1B", "GOOGLE LLC", "77-0493581"), ("Certified", "H-1B", "WAYMO LLC", "81-3622947"),
         ("Certified", "H-1B", "WAL-MART ASSOCIATES, INC.", "71-0794409"),
         ("Certified - Withdrawn", "H-1B", "GOOGLE LLC", "77-0493581"), ("Denied", "H-1B", "GOOGLE LLC", "77-0493581"),
         ("Certified", "E-3 Australian", "GOOGLE LLC", "77-0493581"), ("Certified", "H-1B", "NO NUMBER LLC", None))


def workbook(cases=CASES, heads=HEADS, title="LCA_Disclosure_Data", decided=()) -> bytes:
    """``decided``: the decision dates of the first cases; a case past them has none."""
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.title = title
    wb.active.append(list(heads))
    for i, (status, visa, name, fein) in enumerate(cases):
        row = {"CASE_NUMBER": f"I-200-{i}", "CASE_STATUS": status, "VISA_CLASS": visa, "EMPLOYER_NAME": name,
               "EMPLOYER_FEIN": fein, "DECISION_DATE": decided[i] if i < len(decided) else None}
        wb.active.append([row.get(h) for h in heads])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def page(quarters=((2026, 4), (2026, 3))) -> str:
    """Fiscal 2026 sits in another folder than the years before it, as on the live page."""
    folder = lambda y: "/media" if y >= 2026 else "/sites/dolgov/files/ETA/oflc/pdfs"      # noqa: E731
    return ("<a href='/sites/dolgov/files/ETA/oflc/pdfs/PERM_Disclosure_Data_FY2026_Q4.xlsx'>PERM</a>"
            + "".join(f'<a href="{folder(y)}/LCA_Disclosure_Data_FY{y}_Q{q}.xlsx">LCA</a>' for y, q in quarters))
