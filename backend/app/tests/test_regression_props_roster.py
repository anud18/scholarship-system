"""Property regressions for payment-roster (造冊) item building and validation.

- PR #483: validate_roster_consistency crashed (TypeError in sum) on an item
  whose scholarship_amount was None instead of reporting it.
- PR #1210: a missing 郵局帳號 excluded the student from the roster (and so from
  payment) instead of only flagging it for 補件.
- PR #1247: exclusion reasons showed raw English enum values (e.g. `failed`).
- PR #819 / #920: the roster stored the 學號 where the 身分證字號 belongs, and
  received-months matching needs the 學號 kept separately.
"""

import re
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.models.payment_roster import RosterStatus, StudentVerificationStatus
from app.services.roster_service import RosterService

pytestmark = [pytest.mark.unit, pytest.mark.slow]

AMOUNTS = st.one_of(
    st.none(),
    st.integers(min_value=-5, max_value=50000),
    st.decimals(min_value=-5, max_value=50000, places=2, allow_nan=False, allow_infinity=False),
)


@st.composite
def rosters(draw):
    items = [
        SimpleNamespace(
            is_included=draw(st.booleans()),
            scholarship_amount=draw(AMOUNTS),
            student_id_number=draw(st.sampled_from(["", None, "A123456789"])),
            student_name=draw(st.sampled_from(["", None, "王小明"])),
        )
        for _ in range(draw(st.integers(min_value=0, max_value=6)))
    ]
    included_total = sum(
        (Decimal(str(i.scholarship_amount)) for i in items if i.is_included and i.scholarship_amount is not None),
        Decimal(0),
    )
    return SimpleNamespace(
        items=items,
        qualified_count=draw(st.sampled_from([sum(i.is_included for i in items), draw(st.integers(0, 6))])),
        disqualified_count=sum(not i.is_included for i in items),
        total_amount=draw(st.sampled_from([included_total, included_total + 1])),
        status=draw(st.sampled_from(list(RosterStatus))),
        excel_filename=None,
        minio_object_name=draw(st.sampled_from([None, "rosters/x.xlsx"])),
    )


@settings(max_examples=300, deadline=None)
@given(roster=rosters())
def test_consistency_check_always_reports_instead_of_crashing(roster):
    result = RosterService(db=MagicMock()).validate_roster_consistency(roster)

    assert result["is_valid"] == (result["errors"] == [])
    if result["is_valid"]:
        for item in roster.items:
            assert item.student_id_number and item.student_name
            assert item.scholarship_amount is not None and item.scholarship_amount > 0
    if any(i.scholarship_amount is None for i in roster.items):
        assert not result["is_valid"]


def _service():
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    db.query.return_value.join.return_value.filter.return_value.first.return_value = None
    db.get.return_value = None
    return RosterService(db=db)


@st.composite
def roster_item_inputs(draw):
    bank = draw(
        st.sampled_from([None, {}, {"fields": {}}, {"fields": {"account_number": {"value": "00012345678901"}}}])
    )
    std_pid = draw(st.from_regex(r"\A[A-Z][12][0-9]{8}\Z"))
    std_code = draw(st.from_regex(r"\A[0-9]{7,9}\Z"))
    application = SimpleNamespace(
        id=draw(st.integers(1, 10_000)),
        student_data={"std_pid": std_pid, "std_stdcode": std_code, "std_cname": "王小明", "com_email": "a@b.c"},
        submitted_form_data=bank,
        is_renewal=draw(st.booleans()),
        academic_year=114,
        amount=draw(st.sampled_from([None, 40000])),
        sub_scholarship_type=draw(st.sampled_from(["nstc", "moe_1w", None])),
        scholarship_configuration=SimpleNamespace(
            amount=50000, academic_year=114, scholarship_type=SimpleNamespace(name="博士生獎學金")
        ),
    )
    eligibility = draw(
        st.sampled_from(
            [
                None,
                {"is_eligible": True},
                {"is_eligible": False, "failed_rules": []},
                {"is_eligible": False, "failed_rules": ["在學狀態須為在學"]},
            ]
        )
    )
    status = draw(st.sampled_from(list(StudentVerificationStatus)))
    return application, eligibility, status


ROSTER = SimpleNamespace(id=1, ranking_id=None, academic_year=114, allocation_config_id=None, allocation_year=None)


@settings(max_examples=300, deadline=None)
@given(inputs=roster_item_inputs())
def test_inclusion_depends_only_on_verification_and_eligibility(inputs):
    application, eligibility, status = inputs
    item = _service()._create_roster_item(ROSTER, application, {"message": "ok"}, status, eligibility)

    eligible = not (eligibility and not eligibility.get("is_eligible", True))
    assert item.is_included == (status == StudentVerificationStatus.VERIFIED and eligible)
    assert (item.exclusion_reason is None) == item.is_included


@settings(max_examples=300, deadline=None)
@given(inputs=roster_item_inputs())
def test_exclusion_reasons_never_show_raw_enum_values(inputs):
    application, eligibility, status = inputs
    item = _service()._create_roster_item(ROSTER, application, {"message": "ok"}, status, eligibility)

    if item.exclusion_reason:
        raw_values = {s.value for s in StudentVerificationStatus}
        words = set(re.findall(r"[A-Za-z_]+", item.exclusion_reason))
        assert not words & raw_values, item.exclusion_reason


@settings(max_examples=200, deadline=None)
@given(inputs=roster_item_inputs())
def test_roster_item_keeps_national_id_and_student_number_apart(inputs):
    application, eligibility, status = inputs
    item = _service()._create_roster_item(ROSTER, application, None, status, eligibility)

    assert item.student_id_number == application.student_data["std_pid"]
    assert item.student_number == application.student_data["std_stdcode"]
    assert ("續領" in item.application_identity) == application.is_renewal
