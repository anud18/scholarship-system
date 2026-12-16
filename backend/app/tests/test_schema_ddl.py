"""The replayed DDL in schema_ddl.py must build exactly what create_all() builds."""

import sqlite3

from sqlalchemy import Column, Integer, MetaData, Table, create_engine
from sqlalchemy.pool import StaticPool

from app.db.base_class import Base
from app.tests.schema_ddl import schema_scripts

SCHEMA_QUERY = "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"


def _normalized_schema(connection: sqlite3.Connection) -> list[tuple]:
    return [
        (kind, name, table, " ".join(sql.split()) if sql else sql)
        for kind, name, table, sql in connection.execute(SCHEMA_QUERY)
    ]


def test_create_script_matches_create_all():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    expected = _normalized_schema(engine.raw_connection().driver_connection)
    replayed = sqlite3.connect(":memory:")

    replayed.executescript(schema_scripts()[0])

    assert expected
    assert _normalized_schema(replayed) == expected


def test_drop_script_leaves_an_empty_database():
    create_script, drop_script = schema_scripts()
    connection = sqlite3.connect(":memory:")
    connection.executescript(create_script)

    connection.executescript(drop_script)

    assert _normalized_schema(connection) == []


def test_scripts_pick_up_tables_registered_later():
    metadata = MetaData()
    Table("first", metadata, Column("id", Integer, primary_key=True))
    assert "second" not in schema_scripts(metadata)[0]

    Table("second", metadata, Column("id", Integer, primary_key=True))

    assert "second" in schema_scripts(metadata)[0]
