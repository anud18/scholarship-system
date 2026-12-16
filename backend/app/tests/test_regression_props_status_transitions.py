"""Property regressions for the staff status-transition gate (PR #1004, G16/#978).

The bug: PATCH /applications/{id}/status let ANY staff account set ANY status
(approved→draft, submitted→approved, …), so the review flow could be bypassed
without a trace. The fix is a transition table plus an admin-with-reason
override; these properties pin both the table's shape and the gate.
"""

import asyncio

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.exceptions import ValidationError
from app.models.application import Application
from app.models.enums import ApplicationStatus
from app.models.user import User, UserRole
from app.schemas.application import ApplicationStatusUpdate
from app.services.application_service import ApplicationService

pytestmark = [pytest.mark.unit, pytest.mark.slow]

TABLE = ApplicationService._STAFF_STATUS_TRANSITIONS
STATUSES = [s.value for s in ApplicationStatus]
S = ApplicationStatus
TERMINAL = {S.rejected.value, S.withdrawn.value, S.cancelled.value, S.cancelled_by_challenge.value, S.deleted.value}
FINAL_DECISIONS = {S.approved.value, S.partial_approved.value}
NEVER_A_STAFF_TARGET = {S.draft.value, S.deleted.value, S.submitted.value}


def test_every_status_has_an_explicit_row():
    assert set(TABLE) == set(STATUSES)
    assert all(targets <= set(STATUSES) for targets in TABLE.values())


def test_table_never_reopens_or_unsubmits():
    for source, targets in TABLE.items():
        assert not targets & NEVER_A_STAFF_TARGET, source
        if source in TERMINAL:
            assert targets == set(), source
        if source in FINAL_DECISIONS:
            assert targets <= {S.cancelled.value}, source


class _PastGate(Exception):
    """Raised by the stand-in session once the gate let the update through."""


class _Db:
    def __init__(self, application):
        self.application = application
        self.loaded = False

    async def execute(self, _stmt):
        if self.loaded:
            raise _PastGate
        self.loaded = True

        class _Result:
            def scalar_one_or_none(inner):
                return self.application

        return _Result()

    def __getattr__(self, _name):
        raise _PastGate


@settings(max_examples=400, deadline=None)
@given(
    old=st.sampled_from(STATUSES),
    new=st.sampled_from(STATUSES),
    role=st.sampled_from([UserRole.professor, UserRole.admin, UserRole.super_admin]),
    reason=st.one_of(st.none(), st.just(""), st.just("學院來函更正")),
)
def test_gate_lets_through_exactly_the_table_or_a_reasoned_admin_override(old, new, role, reason):
    service = ApplicationService(_Db(Application(id=1, status=old)))
    update = ApplicationStatusUpdate(status=new, comments=reason)

    try:
        asyncio.run(service.update_application_status(1, User(id=9, role=role), update))
        passed = True
    except _PastGate:
        passed = True
    except ValidationError:
        passed = False

    is_admin = role in (UserRole.admin, UserRole.super_admin)
    if new == old or new in TABLE[old]:
        expected = True
    elif new in (S.draft.value, S.deleted.value):
        expected = False
    else:
        expected = is_admin and bool(reason)
    assert passed == expected
