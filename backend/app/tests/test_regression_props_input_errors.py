"""Property regressions for how bad client input surfaces.

- PR #1307: a value too long for a VARCHAR (or an unknown enum label, a numeric
  overflow) reached PostgreSQL and came back as a 500; ZAP flagged every one.
  The status must follow the SQLSTATE however deep the driver buried it.
- PR #1284: admin-supplied validation regexes are rebuilt from a character
  allowlist; anything outside it must be refused, and no pattern may escape as
  a raw `re.error` / crash.
"""

import asyncio
import re
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.exc import DBAPIError, OperationalError

from app.core.regex_validator import RegexValidationError, safe_regex_match, validate_and_sanitize_pattern
from app.main import dbapi_exception_handler

pytestmark = [pytest.mark.unit, pytest.mark.slow]

# PostgreSQL SQLSTATEs (spec, deliberately not imported from app.core.db_errors).
CLIENT_INPUT = {
    "22001": "value too long",
    "22003": "numeric overflow",
    "22007": "bad datetime",
    "22008": "datetime overflow",
    "22P02": "invalid text representation",
}
CONFLICT = {"23503": "fk violation", "23505": "unique violation"}
SERVER_FAULT = {
    "23502": "not null",
    "23514": "check",
    "22012": "division by zero",
    "42601": "syntax",
    "XX000": "internal",
}
ALL_CODES = sorted({**CLIENT_INPUT, **CONFLICT, **SERVER_FAULT})


class _DriverError(Exception):
    pass


def _driver_chain(code, depth, attr):
    """asyncpg (.sqlstate) or psycopg2 (.pgcode) error buried `depth` causes deep."""
    root = _DriverError("driver")
    setattr(root, attr, code)
    current = root
    for _ in range(depth):
        wrapper = _DriverError("wrapper")
        wrapper.__cause__ = current
        current = wrapper
    return current


def _status(exc):
    request = SimpleNamespace(state=SimpleNamespace(trace_id="t"), url=SimpleNamespace(path="/x"), method="PUT")
    return asyncio.run(dbapi_exception_handler(request, exc)).status_code


@settings(max_examples=200, deadline=None)
@given(code=st.sampled_from(ALL_CODES), depth=st.integers(0, 5), attr=st.sampled_from(["sqlstate", "pgcode"]))
def test_database_errors_map_to_the_status_their_sqlstate_describes(code, depth, attr):
    exc = DBAPIError("UPDATE ...", {}, _driver_chain(code, depth, attr))
    expected = 422 if code in CLIENT_INPUT else 409 if code in CONFLICT else 500
    assert _status(exc) == expected


def test_a_self_referential_cause_chain_still_terminates():
    loop = _DriverError("loop")
    loop.__cause__ = loop
    assert _status(DBAPIError("x", {}, loop)) == 500
    assert _status(OperationalError("x", {}, _DriverError("down"))) == 503


ALLOWED_PATTERN_CHARS = st.one_of(
    st.characters(min_codepoint=0x20, max_codepoint=0x7E), st.characters(min_codepoint=0x4E00, max_codepoint=0x9FFF)
)


@settings(max_examples=300, deadline=None)
@given(pattern=st.text(max_size=30))
def test_pattern_rebuild_is_identity_on_the_allowlist_and_refuses_the_rest(pattern):
    allowed = all(
        0x20 <= ord(c) <= 0x7E or 0x3000 <= ord(c) <= 0x303F or 0x4E00 <= ord(c) <= 0x9FFF or 0xFF00 <= ord(c) <= 0xFFEF
        for c in pattern
    )
    if allowed:
        assert validate_and_sanitize_pattern(pattern) == pattern
    else:
        with pytest.raises(RegexValidationError):
            validate_and_sanitize_pattern(pattern)


@settings(max_examples=200, deadline=None)
@given(pattern=st.text(alphabet=ALLOWED_PATTERN_CHARS, max_size=12), value=st.text(max_size=12))
def test_safe_match_agrees_with_re_or_refuses_cleanly(pattern, value):
    try:
        result = safe_regex_match(pattern, value)
    except RegexValidationError:
        return
    expected = re.match(pattern, value)
    assert (result is None) == (expected is None)
    if result is not None:
        assert result.group(0) == expected.group(0)


@settings(max_examples=50, deadline=None)
@given(value=st.sampled_from(["在職", "退休", "在學", "畢業", "休學", ""]))
def test_cjk_allowlisted_patterns_still_work(value):
    assert (safe_regex_match(r"^(在職|退休)$", value) is not None) == (value in ("在職", "退休"))
