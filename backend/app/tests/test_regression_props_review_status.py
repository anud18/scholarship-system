"""Property regressions for how review verdicts resolve an application's status.

- PR #1233: the overall verdict was judged over only the sub-types decided so
  far. A professor submitting one sub-type at a time could finalize (and, for a
  reject, permanently lock) an application before the rest were reviewed.
- PR #43: split verdicts must surface as partial_approved.
- PR #183 (#182): an approval must not become final while the configured
  pipeline still expects another required reviewer.

`update_application_status` is driven through a stand-in session; the two
DB-backed inputs (per-sub-type cumulative verdicts, "awaits a further reviewer")
are the generated variables.
"""

import asyncio
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.models.application import Application
from app.models.enums import ApplicationStatus
from app.services.review_service import ReviewService

pytestmark = [pytest.mark.unit, pytest.mark.slow]

FINAL = {ApplicationStatus.approved.value, ApplicationStatus.rejected.value, ApplicationStatus.partial_approved.value}
PRE_DECISION = [ApplicationStatus.submitted.value, ApplicationStatus.under_review.value]
SUB_TYPES = ["nstc", "moe_1w", "moe_2w", "custom_x"]
VERDICTS = st.sampled_from(["approved", "rejected"])


class _Db:
    def __init__(self, application, reviewer_role):
        self.application = application
        self.reviewer_role = reviewer_role

    async def get(self, _model, _id):
        return self.application

    async def execute(self, _stmt):
        review = SimpleNamespace(reviewer=SimpleNamespace(role=self.reviewer_role))
        return SimpleNamespace(scalar_one_or_none=lambda: review)


@st.composite
def review_scenarios(draw):
    configured = draw(st.lists(st.sampled_from(SUB_TYPES), min_size=1, max_size=4, unique=True))
    decided = draw(st.lists(st.sampled_from(configured), min_size=1, unique=True))
    verdicts = {code: {"status": draw(VERDICTS)} for code in decided}
    padded = [draw(st.sampled_from([c, c.upper(), f" {c} "])) for c in configured]
    return {
        "configured": padded,
        "normalized": configured,
        "verdicts": verdicts,
        "awaits_further": draw(st.booleans()),
        "role": draw(st.sampled_from(["professor", "college", "admin"])),
        "status": draw(st.sampled_from(PRE_DECISION)),
    }


def _resolve(scenario):
    application = Application(id=1, status=scenario["status"], scholarship_subtype_list=list(scenario["configured"]))
    service = ReviewService(_Db(application, scenario["role"]))

    async def cumulative(_application_id):
        return scenario["verdicts"]

    async def awaits_further(_application, _role):
        return scenario["awaits_further"]

    service.get_subtype_cumulative_status = cumulative
    service._awaits_further_required_review = awaits_further
    return asyncio.run(service.update_application_status(1))


@settings(max_examples=300, deadline=None)
@given(scenario=review_scenarios())
def test_no_final_verdict_until_every_configured_sub_type_is_decided(scenario):
    status = _resolve(scenario)
    if set(scenario["verdicts"]) != set(scenario["normalized"]):
        assert status not in FINAL, f"finalized with undecided sub-types: {scenario}"


@settings(max_examples=300, deadline=None)
@given(scenario=review_scenarios())
def test_fully_decided_verdicts_resolve_exactly(scenario):
    scenario["verdicts"] = {
        code: scenario["verdicts"].get(code, {"status": "approved"}) for code in scenario["normalized"]
    }
    outcomes = {v["status"] for v in scenario["verdicts"].values()}
    status = _resolve(scenario)

    if outcomes == {"rejected"}:
        assert status == ApplicationStatus.rejected.value
    elif scenario["awaits_further"]:
        assert status == ApplicationStatus.under_review.value
    elif outcomes == {"approved"}:
        assert status == ApplicationStatus.approved.value
    else:
        assert status == ApplicationStatus.partial_approved.value
