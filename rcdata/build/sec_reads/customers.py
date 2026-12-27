"""The question ``company.customers`` (#2928): which customers the newest annual report gives a share of revenue.

It reads the text ``company.profile`` reads, cut to what stands around its percentages, without the tagged customers. The
instructions, the cut and the comparison with the other two sources are in :mod:`rcdata.customer_shares`; boards read
``rcdata.read.confirmed_customer_shares``, never this answer alone.

The answer is ``{statements, tags, sic}``: the model's statements, every customer share the same filing tags
(``ixbrl.customer_facts``; None when the stored document could not be read), and the industry code, which says whether
Compustat's share is a rent.
"""
from __future__ import annotations

import gzip
import logging
from dataclasses import replace

from ... import customer_shares as cs
from ..fundamentals import common, filings, ixbrl
from . import company_profile
from .questions import Input, Question, register, writer_for

logger = logging.getLogger(__name__)

ID = "company.customers"
#: What the trial sent; its longest reply had 3,969 tokens, and a cut reply gets twice the room, once.
MAX_TOKENS = 4_000
#: The most calls one DeepSeek run sends: one a company, about 0.0005 USD each.
MAX_CALLS = 2_000


class _Customers(company_profile._Profile):
    customers = False

    def question(self) -> Question:
        return CUSTOMERS

    def fill(self, cik: str, inp: Input) -> Input:
        filled = super().fill(cik, inp)
        text = cs.evidence(list(filled.messages))
        return replace(filled, text=text,
                       messages=(cs.message(self.companies[cik]["name"], cs.day(inp.report_date), text),))

    def finish(self, cik: str, inp: Input, answer: dict) -> dict:
        # Without a percentage to read there is nothing to state, whatever the reply says.
        return {"statements": answer["statements"] if inp.text else [], "tags": _tags(cik, inp.accession),
                "sic": str(self.companies[cik].get("sic") or "")}

    def order(self, ciks: list[str]) -> list[str]:
        """The biggest companies first (``companies``' order), so that a read stopped halfway has the most seen ones."""
        wanted = set(ciks)
        return [c for c in self.companies or company_profile.companies() if c in wanted]


def _tags(cik: str, accession: str) -> list[dict] | None:
    try:
        html = gzip.decompress(filings._doc_path(common.norm_cik(cik), accession).read_bytes()).decode("utf-8", "replace")
        return ixbrl.customer_facts(html)
    except Exception as exc:  # noqa: BLE001 - the reply is paid for: it is stored without tags, and that is said
        logger.warning("%s: the tags of cik %s, %s could not be read: %s", ID, cik, accession, exc)
        return None


_CUSTOMERS = _Customers()
_PROVIDER, _MODEL = writer_for(ID)

CUSTOMERS = Question(
    id=ID, owner=company_profile.OWNER, system=cs.SYSTEM, prompt_version=cs.PROMPT_VERSION, scope=_CUSTOMERS.scope,
    inputs=_CUSTOMERS.inputs, fill=_CUSTOMERS.fill, finish=_CUSTOMERS.finish, order=_CUSTOMERS.order, parse=cs.parse,
    max_tokens=MAX_TOKENS, provider=_PROVIDER, model=_MODEL, max_calls=MAX_CALLS if _PROVIDER == "deepseek" else None)


def register_all() -> None:
    """Register the question. ``rcdata.build`` calls it at import, after the profile's two."""
    register(CUSTOMERS)
