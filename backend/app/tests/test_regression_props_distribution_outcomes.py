"""Property regressions for what a ranking item's 核配 does to its application.

- PR #1187 (#1171): funded renewals (auto-included in college rankings) were
  downgraded by finalize, breaking revoke/suspend and inflating
  rejected_count. The guard now lives in `_classify_outcome` (#1554).
- PR #1554: allocating after 確認分發 left the application's status out of sync.
- PR #1554: 撤銷／停發 students must never be flipped back by the finalize /
  post-finalize sync (the cancelled guard in `_classify_outcome`).
- PR #1244 (dedupe half): with an application in two finalized rankings, the
  preview must key on the duplicate the admin's grid shows.
- PR #845: the synthetic "general" sub-type must be refused for scholarships
  that define real sub-types (and any sub-type for ones that define none).
"""

from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.exceptions import ValidationError
from app.models.enums import CANCELLED_ALLOCATION_STATUSES, ApplicationStatus
from app.services.application_builder import validate_sub_type_for_submission
from app.services.manual_distribution_service import ManualDistributionService, _dedupe_preview_items

pytestmark = [pytest.mark.unit, pytest.mark.slow]

CANCELLED = sorted(getattr(s, "value", s) for s in CANCELLED_ALLOCATION_STATUSES)
QUOTA_STATES = st.sampled_from([None, "ranked", "allocated", "rejected"] + CANCELLED)
classify = ManualDistributionService._classify_outcome
out_of_sync = ManualDistributionService._outcome_out_of_sync


@st.composite
def ranking_items(draw):
    allocated = draw(st.booleans())
    application = SimpleNamespace(
        id=draw(st.integers(1, 5)),
        deleted_at=draw(st.sampled_from([None, None, None, "2026-01-01"])),
        quota_allocation_status=draw(QUOTA_STATES),
        is_renewal=draw(st.booleans()),
        status=draw(st.sampled_from(list(ApplicationStatus))),
        sub_scholarship_type=draw(st.sampled_from([None, "nstc", "moe_1w"])),
        allocation_config_id=draw(st.sampled_from([None, 10, 9])),
    )
    return SimpleNamespace(
        id=draw(st.integers(1, 50)),
        application=application,
        is_allocated=allocated,
        allocated_sub_type=draw(st.sampled_from(["nstc", "moe_1w"])) if allocated else None,
        allocation_config_id=draw(st.sampled_from([None, 10, 9])),
        is_supplementary=draw(st.booleans()),
    )


STILL_ALLOCATED = st.sets(st.integers(1, 5), max_size=3)


@settings(max_examples=400, deadline=None)
@given(item=ranking_items(), still_allocated=STILL_ALLOCATED)
def test_finalize_never_downgrades_renewals_cancelled_or_otherwise_funded_students(item, still_allocated):
    app = item.application
    outcome = classify(item, still_allocated)

    if app.deleted_at is not None or app.quota_allocation_status in CANCELLED:
        assert outcome == "skip"
    elif item.is_allocated and item.allocated_sub_type:
        assert outcome == "approve"
    elif app.is_renewal or app.id in still_allocated:
        assert outcome == "skip"
    if outcome == "revert":
        assert app.quota_allocation_status == "allocated"


@settings(max_examples=300, deadline=None)
@given(item=ranking_items(), still_allocated=STILL_ALLOCATED)
def test_an_approved_item_is_in_sync_exactly_when_the_application_mirrors_it(item, still_allocated):
    if classify(item, still_allocated) != "approve":
        return
    app = item.application
    app.quota_allocation_status = "allocated"
    app.status = ApplicationStatus.approved
    app.sub_scholarship_type = item.allocated_sub_type
    app.allocation_config_id = item.allocation_config_id or app.allocation_config_id
    assert not out_of_sync(item, still_allocated)

    app.status = ApplicationStatus.under_review
    assert out_of_sync(item, still_allocated), "allocated but not approved must be re-synced"


@st.composite
def duplicated_items(draw):
    items = []
    for item_id in range(1, draw(st.integers(1, 10)) + 1):
        app_id = draw(st.integers(1, 4))
        application = SimpleNamespace(
            id=app_id,
            deleted_at=draw(st.sampled_from([None, None, "2026-01-01"])),
            student_data={"std_academyno": draw(st.sampled_from(["E", "C"]))},
        )
        items.append(SimpleNamespace(id=item_id, application=application, is_allocated=draw(st.booleans())))
    return items


@settings(max_examples=300, deadline=None)
@given(items=duplicated_items(), college=st.sampled_from([None, "E", "C"]), data=st.data())
def test_preview_keeps_one_live_item_per_application_preferring_the_on_screen_row(items, college, data):
    staged = data.draw(st.sets(st.sampled_from([i.id for i in items])))
    unique = _dedupe_preview_items(items, college_code=college, staged_ids=staged)

    app_ids = [i.application.id for i in unique]
    assert len(app_ids) == len(set(app_ids))
    for item in unique:
        assert item.application.deleted_at is None
        assert college is None or item.application.student_data["std_academyno"] == college
    for item in unique:
        siblings = [
            i
            for i in items
            if i.application is not None
            and i.application.id == item.application.id
            and i.application.deleted_at is None
            and (college is None or i.application.student_data["std_academyno"] == college)
        ]
        if any(s.id in staged for s in siblings):
            assert item.id in staged


REAL_SUB_TYPE_LISTS = st.lists(st.sampled_from(["nstc", "NSTC", "moe_1w", "moe_2w", "general"]), max_size=4)
CHOICES = st.one_of(st.none(), st.sampled_from(["general", "GENERAL", "nstc", "Nstc", "moe_1w", "moe_2w", "x"]))


@settings(max_examples=300, deadline=None)
@given(sub_types=REAL_SUB_TYPE_LISTS, choice=CHOICES)
def test_submission_sub_type_must_be_a_real_one_whenever_real_ones_exist(sub_types, choice):
    real = {s.lower() for s in sub_types if s.lower() != "general"}
    picked = (choice or "general").lower()
    try:
        validate_sub_type_for_submission(SimpleNamespace(sub_type_list=sub_types), choice)
        accepted = True
    except ValidationError:
        accepted = False
    assert accepted == (picked in real if real else picked == "general")
