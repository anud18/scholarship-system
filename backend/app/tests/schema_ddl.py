"""Schema create/drop for the in-memory test database, compiled once and replayed.

``Base.metadata.create_all()`` recompiles every CREATE TABLE / CREATE INDEX and
probes each table for existence on every call. Doing that once per test was about
70% of the integration lane's runtime; SQLite itself needs a few milliseconds.
``test_schema_ddl.py`` asserts the replayed script builds the same schema.
"""

from functools import lru_cache

from sqlalchemy import MetaData
from sqlalchemy.dialects import sqlite
from sqlalchemy.schema import CreateIndex, CreateTable, DropTable

from app.db.base_class import Base


@lru_cache(maxsize=4)
def _compile_scripts(metadata: MetaData, _table_names: tuple[str, ...]) -> tuple[str, str]:
    dialect = sqlite.dialect()
    tables = metadata.sorted_tables
    create = [
        statement
        for table in tables
        for statement in (
            CreateTable(table, if_not_exists=True),
            *(CreateIndex(index, if_not_exists=True) for index in sorted(table.indexes, key=lambda i: i.name)),
        )
    ]
    drop = [DropTable(table, if_exists=True) for table in reversed(tables)]
    create_script, drop_script = (
        "".join(f"{str(statement.compile(dialect=dialect)).strip()};\n" for statement in statements)
        for statements in (create, drop)
    )
    return create_script, drop_script


def schema_scripts(metadata: MetaData = Base.metadata) -> tuple[str, str]:
    """(create, drop) SQL scripts; recompiled if a later import registers more tables."""
    return _compile_scripts(metadata, tuple(metadata.tables))
