"""IBKR's Flex Web Service, version 3: one saved report of the owner's own account, read-only (#1818).

Two GETs: ``SendRequest`` (key, query number) answers a reference code, ``GetStatement`` (key, reference code) answers
the report's XML. There is no order in this service and none in this file; the Gateway is not used.

The key travels in the address, so nothing here may repeat an address:

- ``urllib`` and not ``httpx``: ``httpx`` logs every full address at INFO, and the dashboard's log is a page anyone on
  the tailnet reads. This client logs nothing.
- Every failure is a :class:`FlexError` with one of the fixed sentences below, raised outside the ``except`` that saw
  the cause, so no traceback carries the library's words.
- Redirects are not followed, and neither is the address IBKR's first answer names.

Spend: every GET is one call on the day's ledger under ``ibkr_flex``; a transport error or an HTTP error is one failure.
"""
from __future__ import annotations

import http.client
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from revenuechaser.core import credentials
from revenuechaser.core.safe_xml import safe_root
from . import spend

PROVIDER = "ibkr_flex"
QUERY_ENV = "RC_IBKR_FLEX_QUERY_ID"
BASE = "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService"
MAX_BYTES = 20 * 1024 * 1024
TIMEOUT_S = 60
#: IBKR allows one request a second and ten a minute for one key.
PAUSE_S = 6.5
#: How long one run waits for a report IBKR is still making.
WAIT_S = 300

#: IBKR's codes that mean "ask again soon"; every other code ends the run.
RETRY = frozenset({"1001", "1004", "1005", "1006", "1007", "1008", "1009", "1018", "1019", "1021"})
#: code -> (kind, sentence). ``kind`` is what the store keeps and the screen reads.
ERRORS: dict[str, tuple[str, str]] = {
    "1003": ("later", "IBKR has no report for that day yet."),
    "1010": ("query", "IBKR no longer supports this kind of query. Make an Activity Flex Query."),
    "1011": ("key", "The Flex Web Service is switched off at IBKR. Switch it on."),
    "1012": ("key", "The IBKR key has expired. Make a new one."),
    "1013": ("key", "IBKR refused the server's address: the key is limited to another IP address."),
    "1014": ("query", "IBKR does not know the query number."),
    "1015": ("key", "IBKR does not know the key."),
    "1016": ("query", "The query names an account IBKR does not accept."),
    "1020": ("query", "IBKR could not read the request."),
    "1025": ("key", "IBKR blocked the key after too many failed attempts. Make a new one."),
}
NOT_SET = ("no_key", "Waiting for the IBKR key.")
BUSY = ("later", "IBKR was still making the report. The next run asks again.")
UNREACHED = ("later", "IBKR did not answer. The next run asks again.")
STRANGE = ("later", "IBKR answered something that is no report. The next run asks again.")
NO_XML = ("query", "The report is no XML. Set the query's format to XML.")
TOO_BIG = ("query", "The report is larger than 20 MB. Take sections out of the query.")

_PLAIN = re.compile(r"[0-9A-Za-z]{1,64}\Z")


class FlexError(Exception):
    """A run that brought no report. ``str()`` is a fixed sentence: no address, no key, no answer text."""

    def __init__(self, kind: str, said: str):
        self.kind, self.said = kind, said
        super().__init__(said)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_a, **_kw):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def configured() -> bool:
    """Whether the key and the query number are both set. Never says what they are."""
    return bool(credentials.key_for(PROVIDER) and _query_id())


def _query_id() -> str:
    return (os.getenv(QUERY_ENV) or "").strip()


def _read(url: str) -> bytes:
    """The body behind ``url``. The one place that touches the network; tests replace it."""
    request = urllib.request.Request(url, headers={"User-Agent": "RevenueChaser/2", "Accept": "text/xml"})
    with _opener.open(request, timeout=TIMEOUT_S) as answer:
        return answer.read(MAX_BYTES + 1)


def _get(step: str, params: dict[str, str]) -> bytes:
    base = (os.getenv("RC_IBKR_FLEX_BASE") or BASE).rstrip("/")
    body = None
    try:
        body = _read(f"{base}/{step}?{urllib.parse.urlencode({**params, 'v': '3'})}")
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        pass                                 # raised below, outside the except: its text can hold the address
    spend.count(PROVIDER, calls=1, failures=int(body is None))
    if body is None:
        raise FlexError(*UNREACHED)
    if len(body) > MAX_BYTES:
        raise FlexError(*TOO_BIG)
    return body


def _code(root: ET.Element | None) -> str | None:
    return None if root is None else (root.findtext("ErrorCode") or "").strip() or None


def fetch(*, sleep=time.sleep, clock=time.monotonic) -> bytes:
    """The saved report's XML as IBKR makes it now. Raises :class:`FlexError`, and nothing else on purpose."""
    key, query = credentials.key_for(PROVIDER), _query_id()
    if not key or not query:
        raise FlexError(*NOT_SET)
    if not _PLAIN.match(key):
        raise FlexError(*ERRORS["1015"])
    if not _PLAIN.match(query):
        raise FlexError(*ERRORS["1014"])
    until = clock() + WAIT_S
    root = _ask("SendRequest", {"t": key, "q": query}, until, sleep, clock)[1]
    reference = (root.findtext("ReferenceCode") or "").strip()
    if not _PLAIN.match(reference):
        raise FlexError(*STRANGE)
    sleep(PAUSE_S)
    body, root = _ask("GetStatement", {"t": key, "q": reference}, until, sleep, clock)
    if root.tag != "FlexQueryResponse":
        raise FlexError(*STRANGE)
    return body


def _ask(step: str, params: dict[str, str], until: float, sleep, clock) -> tuple[bytes, ET.Element]:
    """One step's answer that is no error, asked again while IBKR says "soon" and there is time."""
    while True:
        body = _get(step, params)
        root = safe_root(body)
        if root is None:                     # a page of IBKR's is markup too; a CSV report is not
            raise FlexError(*(STRANGE if step == "SendRequest" or body.lstrip()[:1] == b"<" else NO_XML))
        code = _code(root)
        if code is None:
            return body, root
        if code not in RETRY:
            raise FlexError(*ERRORS.get(code, STRANGE))
        if clock() + PAUSE_S > until:
            raise FlexError(*BUSY)
        sleep(PAUSE_S)
