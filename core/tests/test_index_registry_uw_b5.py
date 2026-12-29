"""B5 (DF100, #371): the index lists ask no provider with a bare ``httpx.get``.

``_uw_get`` was one, with the import-time ``UW_API_KEY``: every exception was answered ``[]``, so a rejected key read as
"sp500 below floor (0 < 400)" in the weekly index-lists job, with no cause. The function is gone; this keeps the bare
call from coming back.
"""
from __future__ import annotations

import ast
import inspect

from revenuechaser.core import index_registry as ir


def test_the_module_makes_no_bare_httpx_request():
    tree = ast.parse(inspect.getsource(ir))
    bare = [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "get"
            and isinstance(n.value, ast.Name) and n.value.id == "httpx"]
    assert bare == []
