"""``frontend/lib/enums.ts`` must mirror the backend enums it shares a name with.

TS members are UPPERCASE; their string values must equal the Python enum values exactly.
When you add an enum value, add it on both sides (plus an Alembic migration for the
PostgreSQL type). Scholarship sub-types are configuration data, not enums.
"""

import enum
import importlib
import inspect
import pathlib
import pkgutil
import re

import pytest

import app.models

ENUMS_TS = pathlib.Path(__file__).resolve().parents[3] / "frontend" / "lib" / "enums.ts"

# Known drift on main when this guard landed. Shrink, never grow.
# EmailStatus.cancelled: TS filter option + initial-schema PG label, no Python member.
KNOWN_TS_ONLY_VALUES = {"EmailStatus": {"cancelled"}}

# The dev container mounts only backend/; CI checks out the whole repo.
pytestmark = pytest.mark.skipif(not ENUMS_TS.exists(), reason="frontend/ not mounted (backend-only container)")


def _python_enums():
    found = {}
    for info in pkgutil.walk_packages(app.models.__path__, "app.models."):
        module = importlib.import_module(info.name)
        for name, cls in vars(module).items():
            if inspect.isclass(cls) and issubclass(cls, enum.Enum) and cls.__module__ == module.__name__:
                found.setdefault(name, []).append({str(member.value) for member in cls})
    return found


def _ts_enums():
    source = ENUMS_TS.read_text(encoding="utf-8")
    return {
        match.group(1): dict(re.findall(r'(\w+)\s*=\s*"([^"]*)"', match.group(2)))
        for match in re.finditer(r"export enum (\w+)\s*\{(.*?)\}", source, re.S)
    }


def test_ts_enum_file_is_parsed():
    assert len(_ts_enums()) >= 20


def test_ts_enum_members_are_uppercase():
    offenders = [
        f"{name}.{member}" for name, members in _ts_enums().items() for member in members if member != member.upper()
    ]
    assert not offenders, f"TS enum members must be UPPERCASE: {offenders}"


def test_ts_enum_values_match_python():
    python = _python_enums()
    drift = []
    for name, members in _ts_enums().items():
        for py_values in python.get(name, []):
            ts_values = set(members.values())
            ts_only = ts_values - py_values - KNOWN_TS_ONLY_VALUES.get(name, set())
            py_only = py_values - ts_values
            if ts_only or py_only:
                drift.append(f"{name}: ts-only={sorted(ts_only)} python-only={sorted(py_only)}")
    assert not drift, f"enums.ts out of sync with backend enums: {drift}"
