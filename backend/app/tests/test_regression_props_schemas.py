"""Property regressions for request/snapshot schemas.

- PR #871: the renewal-review-date rule was a field_validator reading flags
  through `values.data`, which depends on field-definition order — the rule
  must hold for every flag/date combination.
- PR #473 (#459): leading-underscore snapshot fields (`_api_fetched_at`, …)
  are private attributes in Pydantic v2, so the metadata was silently dropped.
"""

from datetime import datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.schemas.scholarship_configuration import ScholarshipConfigurationCreate
from app.schemas.student_snapshot import StudentSnapshotSchema

pytestmark = [pytest.mark.unit, pytest.mark.slow]

DATES = st.one_of(st.none(), st.datetimes(min_value=datetime(2024, 1, 1), max_value=datetime(2027, 1, 1)))
BASE_CONFIG = {
    "scholarship_type_id": 1,
    "academic_year": 114,
    "config_name": "114 博士生獎學金",
    "config_code": "phd_114",
    "amount": 40000,
}


@settings(max_examples=300, deadline=None)
@given(
    prof_flag=st.booleans(),
    prof_start=DATES,
    prof_end=DATES,
    college_flag=st.booleans(),
    college_start=DATES,
    college_end=DATES,
)
def test_renewal_review_dates_are_accepted_exactly_when_their_step_is_required(
    prof_flag, prof_start, prof_end, college_flag, college_start, college_end
):
    payload = {
        **BASE_CONFIG,
        "renewal_requires_professor_review": prof_flag,
        "renewal_professor_review_start": prof_start,
        "renewal_professor_review_end": prof_end,
        "renewal_requires_college_review": college_flag,
        "renewal_college_review_start": college_start,
        "renewal_college_review_end": college_end,
    }
    expected_ok = (prof_flag or not (prof_start or prof_end)) and (college_flag or not (college_start or college_end))

    try:
        ScholarshipConfigurationCreate(**payload)
        accepted = True
    except ValidationError:
        accepted = False
    assert accepted == expected_ok


@settings(max_examples=200, deadline=None)
@given(
    fetched_at=st.datetimes(min_value=datetime(2024, 1, 1), max_value=datetime(2030, 1, 1)),
    status=st.sampled_from(["success", "error", "partial"]),
    message=st.one_of(st.none(), st.text(max_size=20)),
)
def test_snapshot_metadata_survives_a_validate_dump_round_trip(fetched_at, status, message):
    example = StudentSnapshotSchema.model_config["json_schema_extra"]["example"]
    raw = {**example, "_api_fetched_at": fetched_at, "_term_data_status": status, "_term_error_message": message}
    dumped = StudentSnapshotSchema.model_validate(raw).model_dump(by_alias=True)

    assert dumped["_api_fetched_at"] == fetched_at
    assert dumped["_term_data_status"] == status
    assert dumped["_term_error_message"] == message


@settings(max_examples=100, deadline=None)
@given(start=st.datetimes(min_value=datetime(2024, 1, 1), max_value=datetime(2027, 1, 1)), days=st.integers(-30, 30))
def test_effective_window_end_must_follow_start(start, days):
    payload = {**BASE_CONFIG, "effective_start_date": start, "effective_end_date": start + timedelta(days=days)}
    try:
        ScholarshipConfigurationCreate(**payload)
        accepted = True
    except ValidationError:
        accepted = False
    assert accepted == (days > 0)
