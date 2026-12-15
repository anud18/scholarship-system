"""Alembic migrations must check for existing objects before DDL.

Dev and staging databases are rebuilt and re-migrated often, so a bare
``op.create_table`` / ``op.add_column`` / ``op.create_index`` fails on a database that
already has the object. Guard DDL with the inspector, e.g.::

    inspector = sa.inspect(op.get_bind())
    if "new_table" not in inspector.get_table_names():
        op.create_table("new_table", ...)

(``IF NOT EXISTS`` in raw SQL or ``if_not_exists=True`` also count.)
"""

import pathlib
import re

VERSIONS_DIR = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions"

DDL = re.compile(r"\bop\.(create_table|add_column|create_index)\(")
EXISTENCE_CHECK = re.compile(
    r"inspect\(|get_table_names|has_table|get_columns|get_indexes|IF NOT EXISTS|if_not_exists", re.IGNORECASE
)

# Unguarded on main when this check landed. Never add to this set.
BASELINE = {"20251028_add_performance_indexes.py"}


def test_versions_dir_has_migrations():
    assert len(list(VERSIONS_DIR.glob("*.py"))) > 50


def test_migrations_guard_ddl_with_existence_checks():
    offenders = sorted(
        path.name
        for path in VERSIONS_DIR.glob("*.py")
        if path.name not in BASELINE
        and DDL.search(text := path.read_text(encoding="utf-8"))
        and not EXISTENCE_CHECK.search(text)
    )
    assert not offenders, f"Guard DDL with inspector existence checks (see module docstring): {offenders}"
