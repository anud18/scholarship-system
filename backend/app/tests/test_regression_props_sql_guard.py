"""Property regressions for the read-only SQL guard on admin condition queries.

- PR #1254 (review fix 549095d3): masking blanked double-quoted identifiers
  before the forbidden-name scan, so `SELECT "pg_read_file"('/etc/passwd')`
  passed while the unquoted form was refused. PostgreSQL resolves both to the
  same function, so quoting must never change the verdict.
"""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.sql_read_only_guard import FORBIDDEN_IDENTIFIERS, FORBIDDEN_KEYWORDS, describe_if_unsafe

pytestmark = [pytest.mark.unit, pytest.mark.slow]

SAFE_NAMES = ["lower", "coalesce", "std_cname", "trm_academyno", "count", "upper"]
NAMES = st.sampled_from(list(FORBIDDEN_IDENTIFIERS) + list(FORBIDDEN_KEYWORDS) + SAFE_NAMES)


def quoted(name, case):
    return f'"{case(name)}"'


@settings(max_examples=300, deadline=None)
@given(name=NAMES, case=st.sampled_from([str.lower, str.upper, str]), shape=st.sampled_from(["call", "column"]))
def test_quoting_an_identifier_never_changes_the_verdict(name, case, shape):
    def build(ident):
        if shape == "call":
            return f"SELECT {ident}('x') FROM students WHERE std_degree = '1'"
        return f"SELECT {ident} FROM students WHERE std_degree = '1'"

    plain = describe_if_unsafe(build(case(name)))
    assert (describe_if_unsafe(build(quoted(name, case))) is None) == (plain is None)


@settings(max_examples=200, deadline=None)
@given(name=NAMES)
def test_a_forbidden_name_inside_a_string_literal_is_only_data(name):
    """Guards against over-correcting #1254: string literals stay data.

    Also passes on the pre-fix code; bites when `_mask` stops blanking literals.
    """
    sql = f"SELECT std_cname FROM students WHERE note = '{name}'"
    assert describe_if_unsafe(sql) is None
