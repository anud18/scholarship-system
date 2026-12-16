"""Property regressions for Application status predicates (PR #28).

The bug: the predicates compared the DB-loaded status (an ApplicationStatus
MEMBER) against `.value` strings, so `is_editable`, `can_be_reviewed` and
`get_review_stage` were wrong for every application read from the database.
The spec below is written out by hand, not imported from the model.
"""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.models.application import Application
from app.models.enums import ApplicationStatus as S

pytestmark = [pytest.mark.unit, pytest.mark.slow]

STUDENT_EDITABLE = {S.draft, S.returned}
REVIEWABLE = {S.submitted, S.under_review}
CLOSED = {S.withdrawn, S.cancelled, S.cancelled_by_challenge, S.deleted}


@settings(max_examples=200, deadline=None)
@given(status=st.sampled_from(list(S)), is_renewal=st.booleans())
def test_status_predicates_match_the_spec_for_db_loaded_members(status, is_renewal):
    app = Application(status=status, is_renewal=is_renewal)

    assert app.is_editable == (status in STUDENT_EDITABLE)
    assert app.is_submitted == (status != S.draft)
    assert app.can_be_reviewed == (status in REVIEWABLE)
    assert app.is_staff_form_editable == (status not in STUDENT_EDITABLE | CLOSED)

    stage = app.get_review_stage()
    if status not in REVIEWABLE:
        assert stage is None
    else:
        prefix = "renewal" if is_renewal else "general"
        suffix = "professor" if status == S.submitted else "college"
        assert stage == f"{prefix}_{suffix}"
