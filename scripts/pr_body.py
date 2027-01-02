"""What the gates that read a pull request's body share (``dfss_gate``, ``live_check_gate``, ``design_check_gate``,
``shrinks_gate``): the lines of one label, whether an escape names a reason, and a print the runner cannot take for a
command. The body is whatever its writer typed, so each step is linear in its length."""
from __future__ import annotations

import re

MARKUP = " \t>#*-+_`"            # what Markdown puts around a label: a quote, a heading, a list, bold, code
PLACEHOLDER = re.compile(r"^(tbd|todo|n/?a|-+|\?+|)[.:;!]*$", re.I)  # "TBD." is still a placeholder
NA = re.compile(r"n/?a\s*[-:–—]+\s*(.*)$", re.I | re.S)


def visible(body: str) -> str:
    """The body without its closed HTML comments: nobody reads a line in one."""
    out, rest = [], body or ""
    while True:
        text, _, comment = rest.partition("<!--")
        _, closed, after = comment.partition("-->")
        if not closed:
            return "".join([*out, rest])
        out.append(text)
        rest = after


def lines(label: str, body: str) -> list[str]:
    """What stands after ``label:`` on each line that starts with it, whatever markup is around it. An open box
    (``- [ ]``) says it is not done, so it is none."""
    out = []
    for line in visible(body).splitlines():
        name, colon, value = line.partition(":")
        name = name.strip(MARKUP)
        if name[:3].lower() == "[x]":
            name = name[3:].strip(MARKUP)
        if colon and name.lower() == label.lower():
            out.append(value.strip(" \t*`"))
    return out


def reason(value: str) -> str | None:
    """The reason of ``n/a - <reason>``; None when it gives none ("n/a", "n/a - TBD", "<reason>" copied from the help)."""
    found = NA.match(value)
    why = found[1].strip() if found else ""
    bare = why.strip(' \t*_`()"…')           # "(TBD)", "**TBD**"
    return None if PLACEHOLDER.match(bare) or re.fullmatch(r"<[^>]*>\W*", bare) else why


def say(text: str) -> None:
    """Print it for the run's log. The runner takes ``##[...]`` anywhere in a printed line for a command."""
    print(text.replace("##[", "# #["))
