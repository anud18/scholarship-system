"""Property regressions for the college (academy) code table and its normalizers.

- PR #1407: code 8 and code A were both 人社院, so the 學院 role / quota
  dropdowns offered the same college twice.
- PR #1471: any string (typos, "../../etc/passwd") was stored as a user's
  college_code, silently stranding the account with an empty college view.
"""

import asyncio

import pytest
from fastapi import HTTPException
from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.college_mappings import (
    ACADEMY_CODE_KEYS,
    COLLEGE_MAPPINGS,
    COLLEGE_MAPPINGS_EN,
    MERGED_ACADEMY_CODES,
    ORIGINAL_ACADEMY_CODES_KEY,
    get_all_colleges,
    normalize_student_academy,
)
from app.utils.college_code import UNKNOWN_COLLEGE_CODE, normalize_college_code, require_known_college_code

pytestmark = [pytest.mark.unit, pytest.mark.slow]

KNOWN_CODES = sorted(COLLEGE_MAPPINGS)
CODE_LIKE = st.one_of(
    st.sampled_from(KNOWN_CODES + sorted(MERGED_ACADEMY_CODES)),
    st.text(max_size=12),
)
PADDED_CODE = st.tuples(
    st.sampled_from(KNOWN_CODES + sorted(MERGED_ACADEMY_CODES)),
    st.sampled_from(["", " ", "  ", "\t"]),
    st.sampled_from(["", " ", "\n"]),
    st.booleans(),
).map(lambda t: t[1] + (t[0].lower() if t[3] else t[0]) + t[2])


def test_every_college_option_has_a_distinct_name():
    for lang in ("zh", "en"):
        colleges = get_all_colleges(lang)
        names = [c["name"] for c in colleges]
        en_names = [c["name_en"] for c in colleges]
        assert len(names) == len(set(names)), names
        assert len(en_names) == len(set(en_names)), en_names


def test_zh_and_en_tables_cover_the_same_codes():
    assert set(COLLEGE_MAPPINGS) == set(COLLEGE_MAPPINGS_EN)
    assert not set(MERGED_ACADEMY_CODES) & set(COLLEGE_MAPPINGS)
    assert set(MERGED_ACADEMY_CODES.values()) <= set(COLLEGE_MAPPINGS)


@settings(max_examples=200, deadline=None)
@given(raw=st.one_of(st.none(), CODE_LIKE, PADDED_CODE))
def test_normalize_college_code_is_idempotent_and_never_yields_a_retired_or_blank_code(raw):
    code = normalize_college_code(raw)

    assert normalize_college_code(code) == code
    if code is not None:
        assert code == code.strip() and code != ""
        assert code not in MERGED_ACADEMY_CODES


@settings(max_examples=150, deadline=None)
@given(raw=PADDED_CODE)
def test_padding_and_case_never_change_which_college_a_code_names(raw):
    code = normalize_college_code(raw)
    assert code in COLLEGE_MAPPINGS


RECORD_VALUES = st.one_of(
    st.none(), st.integers(), st.sampled_from(KNOWN_CODES + ["Y", " Y ", "y"]), st.text(max_size=4)
)


@settings(max_examples=200, deadline=None)
@given(
    record=st.dictionaries(
        st.sampled_from(list(ACADEMY_CODE_KEYS) + ["trm_academyname", "std_name", "std_depno"]),
        RECORD_VALUES,
        max_size=7,
    )
)
def test_normalize_student_academy_removes_retired_codes_without_losing_the_raw_value(record):
    before = dict(record)
    result = normalize_student_academy(record)

    assert record == before, "input record must not be mutated"
    assert normalize_student_academy(result) == result
    for key in ACADEMY_CODE_KEYS:
        value = result.get(key)
        assert not (isinstance(value, str) and value.strip() in MERGED_ACADEMY_CODES)
        if isinstance(before.get(key), str) and before[key].strip() in MERGED_ACADEMY_CODES:
            assert result[ORIGINAL_ACADEMY_CODES_KEY][key] == before[key]
    for key in ("std_name", "std_depno"):
        assert result.get(key) == before.get(key)


class _AcademyTableDb:
    """Async session stand-in: `scalar(select(Academy.id).where(code == x))` hits a fixed code set."""

    def __init__(self, codes):
        self.codes = set(codes)

    async def scalar(self, stmt):
        (looked_up,) = stmt.compile().params.values()
        return 1 if looked_up in self.codes else None


@settings(max_examples=200, deadline=None)
@given(raw=st.one_of(st.none(), st.text(max_size=20), PADDED_CODE))
def test_only_codes_in_the_academies_table_are_ever_stored(raw):
    db = _AcademyTableDb(KNOWN_CODES)
    try:
        stored = asyncio.run(require_known_college_code(db, raw))
    except HTTPException as exc:
        assert exc.status_code == 422
        assert exc.detail == UNKNOWN_COLLEGE_CODE, "rejected value must not be echoed"
        return

    assert stored is None or stored in db.codes
    if stored is None:
        assert raw is None or raw.strip() == ""
