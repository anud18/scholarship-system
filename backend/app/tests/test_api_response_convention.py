"""Endpoints return the ``{success, message, data}`` ApiResponse dict, never a ``response_model=``.

The frontend client (``frontend/lib/api/client.ts``) detects the wrapped shape by
``"success" in data && "message" in data``; a ``response_model`` endpoint silently
falls through to its raw-body path. Return
``{"success": True, "message": "...", "data": obj.model_dump()}`` instead.
"""

import ast
import pathlib

API_DIR = pathlib.Path(__file__).resolve().parents[1] / "api"


def _response_model_uses():
    for path in sorted(API_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and any(kw.arg == "response_model" for kw in node.keywords):
                yield f"{path.relative_to(API_DIR.parent)}:{node.lineno}"


def test_no_response_model_on_routes():
    offenders = list(_response_model_uses())
    assert not offenders, (
        "Drop response_model= and return the {success, message, data} dict " f"(see module docstring): {offenders}"
    )
