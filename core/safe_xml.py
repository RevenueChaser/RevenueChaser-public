"""XML from outside, parsed with the standard library and with no document type (#1818)."""
from __future__ import annotations

import xml.etree.ElementTree as ET


def safe_root(body: bytes) -> ET.Element | None:
    """The parsed answer, or None when it is no XML, or carries a document type: an entity in one can grow without
    end. A null byte means another encoding than the UTF-8 the two markers are looked for in."""
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body or b"\x00" in body:
        return None
    try:
        return ET.fromstring(body)
    except ET.ParseError:
        return None
