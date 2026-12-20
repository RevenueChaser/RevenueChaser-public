"""Prometheus text exposition helpers shared by the v1 metrics page and the v2 door (#2241 xs2-44-I5)."""
from __future__ import annotations


def label_value(value) -> str:
    """A label value in Prometheus' exposition format: backslash, double quote and newline escaped.

    Not an HTML escaper, so not ``html_safe.esc``: that one writes ``&quot;``, which Prometheus would read as four
    literal characters. The exposition format wants ``\\"``."""
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
