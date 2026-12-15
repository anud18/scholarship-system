"""Tests must not build ORM models with ``Model.__new__(Model)`` / ``object.__new__(Model)``.

That bypasses ``__init__``, so ``_sa_instance_state`` is missing and the first
instrumented-attribute write raises ``'NoneType' object has no attribute 'set'``.
Use ``Model(**defaults)``; for non-column keys or relationship stubs use
``m = Model(); m.__dict__.update(...)``. Plain services may still use ``__new__``.
"""

import ast
import pathlib

import app.models  # noqa: F401  (registers every mapper)
from app.db.base_class import Base

TESTS_DIR = pathlib.Path(__file__).resolve().parent
MODEL_NAMES = {mapper.class_.__name__ for mapper in Base.registry.mappers}


def _new_target(call):
    func = call.func
    if not (isinstance(func, ast.Attribute) and func.attr == "__new__" and call.args):
        return None
    arg = call.args[0]
    return arg.id if isinstance(arg, ast.Name) else arg.attr if isinstance(arg, ast.Attribute) else None


def test_model_registry_loaded():
    assert "Application" in MODEL_NAMES


def test_no_orm_model_built_via_dunder_new():
    offenders = [
        f"{path.name}:{node.lineno}"
        for path in sorted(TESTS_DIR.rglob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call) and _new_target(node) in MODEL_NAMES
    ]
    assert not offenders, f"Build models with Model(**defaults), not __new__: {offenders}"
