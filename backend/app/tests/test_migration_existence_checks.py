"""Alembic migrations must guard every DDL call with an existence check.

Dev and staging databases are rebuilt and re-migrated often, so a bare create fails on a
database that already has the object. Every ``op.create_table`` / ``add_column`` /
``create_index`` / ``create_foreign_key`` / ``create_unique_constraint`` /
``create_check_constraint`` call outside ``downgrade()`` must sit inside an ``if``/``try``
that checks for it, or pass ``if_not_exists=True``::

    inspector = sa.inspect(op.get_bind())
    if "new_table" not in inspector.get_table_names():
        op.create_table("new_table", ...)

Raw ``op.execute`` SQL that creates a type/table/index or adds a column/enum value must
use ``IF NOT EXISTS`` (or a ``DO $$ ... EXCEPTION`` block), or be guarded the same way.
"""

import ast
import pathlib
import re

VERSIONS_DIR = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions"

DDL_OPS = {
    "create_table",
    "add_column",
    "create_index",
    "create_foreign_key",
    "create_unique_constraint",
    "create_check_constraint",
}
RAW_DDL = re.compile(r"\b(CREATE\s+(TYPE|TABLE|INDEX|UNIQUE\s+INDEX)|ADD\s+COLUMN|ADD\s+VALUE)\b", re.IGNORECASE)
RAW_GUARD = re.compile(r"IF\s+NOT\s+EXISTS|DO\s*\$\$|EXCEPTION\s+WHEN", re.IGNORECASE)

# Files with unguarded DDL when this check landed. Never add to this set; new
# migrations must pass.
BASELINE = {
    "20251028_add_bank_verification_tasks_table.py",
    "20251028_add_performance_indexes.py",
    "20251028_add_review_stage_to_applications.py",
    "20260513_add_deadline_to_document_requests.py",
    "20260521_revoke_suspend.py",
    "20260608_shared_quota_pools_add.py",
    "5ee2f1e2708b_add_payment_roster_tables.py",
    "add_renewal_review_flags_001.py",
    "audit_evidence_fk_policy_001.py",
    "d5e18b9d8e3a_add_cascade_delete_to_college_reviews.py",
}


def _parents(tree):
    return {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}


def _is_ddl(call):
    func = call.func
    if not (
        isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in ("op", "batch_op")
    ):
        return False
    if func.attr in DDL_OPS:
        return not any(kw.arg == "if_not_exists" for kw in call.keywords)
    if func.attr == "execute" and call.args:
        sql = ast.unparse(call.args[0])
        return bool(RAW_DDL.search(sql)) and not RAW_GUARD.search(sql)
    return False


def _unguarded_lines(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    parents = _parents(tree)
    lines = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and _is_ddl(node)):
            continue
        current, guarded, function = node, False, None
        while current in parents:
            current = parents[current]
            guarded = guarded or isinstance(current, (ast.If, ast.Try))
            if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                function = current.name
                break
        if function != "downgrade" and not guarded:
            lines.append(node.lineno)
    return lines


def test_versions_dir_has_migrations():
    assert len(list(VERSIONS_DIR.glob("*.py"))) > 50


def test_every_ddl_call_is_guarded():
    offenders = {
        path.name: lines
        for path in sorted(VERSIONS_DIR.glob("*.py"))
        if path.name not in BASELINE and (lines := _unguarded_lines(path))
    }
    assert not offenders, f"Guard each DDL call with an existence check (see module docstring): {offenders}"


def test_baseline_only_shrinks():
    stale = sorted(
        name for name in BASELINE if not (VERSIONS_DIR / name).exists() or not _unguarded_lines(VERSIONS_DIR / name)
    )
    assert not stale, f"Remove fixed/deleted files from BASELINE: {stale}"
