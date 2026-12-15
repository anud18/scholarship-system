"""Enum storage convention: Python member name == stored value == PostgreSQL label.

Every SQLAlchemy ``Enum`` column must persist ``.value`` (pass
``values_callable=lambda obj: [e.value for e in obj]``); otherwise SQLAlchemy writes
member *names* and reads fail with ``LookupError: '<x>' is not among the defined enum
values``. Shared enums in ``app.models.enums`` use lowercase members whose name equals
the value. Model-local enums may use other values (e.g. ``EmployeeStatus`` is Chinese).
"""

import enum
import inspect

from sqlalchemy import Enum as SAEnum

import app.models  # noqa: F401  (registers every mapper on Base.metadata)
from app.db.base_class import Base
from app.models import enums as shared_enums


def _enum_columns():
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            if isinstance(column.type, SAEnum) and column.type.enum_class is not None:
                yield table.name, column


def test_enum_columns_store_values_not_names():
    offenders = [
        f"{table}.{column.name}"
        for table, column in _enum_columns()
        if list(column.type.enums) != [str(member.value) for member in column.type.enum_class]
    ]
    assert not offenders, f"Add values_callable=lambda obj: [e.value for e in obj] to: {offenders}"


def test_enum_columns_exist():
    assert sum(1 for _ in _enum_columns()) > 0


def test_shared_enum_member_names_equal_values():
    offenders = [
        f"{cls.__name__}.{member.name}={member.value!r}"
        for cls in vars(shared_enums).values()
        if inspect.isclass(cls) and issubclass(cls, enum.Enum) and cls.__module__ == shared_enums.__name__
        for member in cls
        if member.name != member.value
    ]
    assert not offenders, f"Shared enum members must be lowercase and equal their value: {offenders}"
