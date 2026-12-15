"""Endpoints return the ``{success, message, data}`` ApiResponse shape, never a ``response_model=``.

The frontend client (``frontend/lib/api/client.ts``) detects the wrapped shape by
``"success" in data && "message" in data``; anything else silently falls through to its
raw-body path. Return ``{"success": True, "message": "...", "data": obj.model_dump()}``
(or ``ApiResponse(...)``). A bare Pydantic model such as ``PaginatedResponse`` is not
wrapped: put it under ``data=``.
"""

import ast
import importlib
import inspect
import pathlib

from pydantic import BaseModel

APP_DIR = pathlib.Path(__file__).resolve().parents[1]
API_DIR = APP_DIR / "api"
ROUTE_METHODS = {"get", "post", "put", "patch", "delete"}
WRAPPER_FIELDS = {"success", "message"}


def _module_trees():
    for path in sorted(API_DIR.rglob("*.py")):
        yield path, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _is_route(func):
    return any(
        isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr in ROUTE_METHODS
        for dec in func.decorator_list
    )


def _returned_class_name(node):
    """Name of the class a ``return X(...)`` / ``return X.model_validate(...)`` builds, else None."""
    if not isinstance(node, ast.Return) or not isinstance(node.value, ast.Call):
        return None
    func = node.value.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute) and func.attr in ("model_validate", "model_construct"):
        return func.value.id if isinstance(func.value, ast.Name) else None
    return None


def test_no_response_model_on_routes():
    offenders = [
        f"{path.relative_to(APP_DIR)}:{node.lineno}"
        for path, tree in _module_trees()
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and any(kw.arg == "response_model" for kw in node.keywords)
    ]
    assert not offenders, f"Drop response_model= and return the ApiResponse dict (see module docstring): {offenders}"


def test_routes_do_not_return_unwrapped_pydantic_models():
    offenders = []
    for path, tree in _module_trees():
        module_name = ".".join(path.relative_to(APP_DIR.parent).with_suffix("").parts)
        namespace = None
        for func in ast.walk(tree):
            if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)) or not _is_route(func):
                continue
            for node in ast.walk(func):
                name = _returned_class_name(node)
                if name is None:
                    continue
                namespace = namespace or vars(importlib.import_module(module_name))
                cls = namespace.get(name)
                if inspect.isclass(cls) and issubclass(cls, BaseModel) and not WRAPPER_FIELDS <= set(cls.model_fields):
                    offenders.append(f"{path.relative_to(APP_DIR)}:{node.lineno} returns {name}")
    assert not offenders, f"Wrap Pydantic results in the ApiResponse shape (see module docstring): {offenders}"
