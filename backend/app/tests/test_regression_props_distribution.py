"""Property regressions for the 預設分發 planner (`_compute_suggestions`).

- PR #29: the student's sub-type preference order was ignored.
- PR #1162: sub-types a reviewer rejected (不同意) were still allocated.
- PR #1242: "NSTC" / " nstc" vs "nstc" never matched, so 預設分發 silently
  allocated nobody on staging.
- PR #1244: the plan was computed against saved state, not the rows on the
  admin's screen, overwriting hand-staged decisions.
- PR #1414: sub-types still awaiting a required professor verdict (教授未推薦)
  were allocated.
- PR #1439: MOE (moe_1w) must lead the preference order whatever was stored.
"""

import copy
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.models.enums import CANCELLED_ALLOCATION_STATUSES
from app.services.manual_distribution_service import _compute_suggestions

pytestmark = [pytest.mark.unit, pytest.mark.slow]

SUB_TYPES = ["nstc", "moe_1w", "moe_2w"]
OWN, LINKED = 10, 9
COLLEGES = ["E", "C"]
ALLOWED = {st_: [OWN, LINKED] for st_ in SUB_TYPES}
CANCELLED = sorted(getattr(s, "value", s) for s in CANCELLED_ALLOCATION_STATUSES)


def norm(code):
    return (code or "").lower().strip()


def spelled(code):
    """Any case/padding spelling of a canonical sub-type code."""
    return st.sampled_from([code, code.upper(), f" {code}", f"{code} ", code.capitalize()])


@st.composite
def students(draw, item_id):
    applied = draw(st.lists(st.sampled_from(SUB_TYPES), max_size=3, unique=True))
    prefs = draw(st.permutations(applied)) if applied and draw(st.booleans()) else []
    application = SimpleNamespace(
        id=item_id + 1000,
        is_renewal=draw(st.booleans()),
        previous_application_id=None,
        quota_allocation_status=draw(st.sampled_from([None, None, None] + CANCELLED)),
        student_data={"std_academyno": draw(st.sampled_from(COLLEGES))},
        scholarship_subtype_list=[draw(spelled(c)) for c in applied],
        sub_type_preferences=[draw(spelled(c)) for c in prefs] or None,
    )
    return SimpleNamespace(
        id=item_id,
        rank_position=draw(st.integers(1, 50)),
        is_allocated=draw(st.booleans()),
        college_rejected=draw(st.booleans()) and draw(st.booleans()),
        application=application,
    )


@st.composite
def plans(draw):
    n = draw(st.integers(1, 8))
    items = [draw(students(i + 1)) for i in range(n)]
    app_ids = [i.application.id for i in items]
    subset = st.sets(st.sampled_from(SUB_TYPES), max_size=2)
    return {
        "items": items,
        "quota": {(cid, s, c): draw(st.integers(0, 2)) for cid in (OWN, LINKED) for s in SUB_TYPES for c in COLLEGES},
        "rejected": {a: draw(subset) for a in app_ids if draw(st.booleans())},
        "unreviewed": {a: draw(subset) for a in app_ids if draw(st.booleans())},
        "undecided": draw(st.one_of(st.none(), st.sets(st.sampled_from([i.id for i in items])))),
    }


def run(plan, quota=None):
    tracker = dict(plan["quota"] if quota is None else quota)
    results = _compute_suggestions(
        unique_items=plan["items"],
        default_prefs=list(SUB_TYPES),
        prev_alloc_configs={},
        allowed_configs_by_sub_type=ALLOWED,
        quota_tracker=tracker,
        own_config_id=OWN,
        rejected_map=plan["rejected"],
        undecided_ids=plan["undecided"],
        unreviewed_map=plan["unreviewed"],
    )
    return results, tracker


def _undecided(plan):
    if plan["undecided"] is None:
        return [i for i in plan["items"] if not i.is_allocated]
    return [i for i in plan["items"] if i.id in plan["undecided"]]


@settings(max_examples=400, deadline=None)
@given(plan=plans())
def test_every_suggestion_is_allowed_and_within_quota(plan):
    results, tracker = run(plan)
    by_id = {i.id: i for i in plan["items"]}

    assert sorted(r["ranking_item_id"] for r in results) == sorted(i.id for i in _undecided(plan))
    assert all(v >= 0 for v in tracker.values())

    used = {}
    for r in results:
        if r["sub_type_code"] is None:
            continue
        app = by_id[r["ranking_item_id"]].application
        code = norm(r["sub_type_code"])
        college = app.student_data["std_academyno"]
        key = (r["allocation_config_id"], r["sub_type_code"], college)
        used[key] = used.get(key, 0) + 1

        assert not by_id[r["ranking_item_id"]].college_rejected
        assert app.quota_allocation_status not in CANCELLED
        assert code not in plan["rejected"].get(app.id, set())
        assert code not in plan["unreviewed"].get(app.id, set())
        applied = {norm(c) for c in app.scholarship_subtype_list}
        assert not applied or code in applied
        assert r["sub_type_code"] in SUB_TYPES, "must be written in the config's canonical spelling"

    for key, count in used.items():
        assert count == plan["quota"][key] - tracker[key]


@settings(max_examples=300, deadline=None)
@given(plan=plans())
def test_spelling_of_sub_type_codes_never_changes_the_plan(plan):
    canonical = copy.deepcopy(plan)
    for item in canonical["items"]:
        app = item.application
        app.scholarship_subtype_list = [norm(c) for c in app.scholarship_subtype_list]
        app.sub_type_preferences = [norm(c) for c in app.sub_type_preferences] if app.sub_type_preferences else None

    assert run(plan)[0] == run(canonical)[0]


@settings(max_examples=300, deadline=None)
@given(plan=plans())
def test_with_ample_quota_everyone_gets_their_top_eligible_preference_moe_first(plan):
    ample = {key: 100 for key in plan["quota"]}
    results, _ = run(plan, quota=ample)
    by_id = {i.id: i for i in plan["items"]}

    for r in results:
        item = by_id[r["ranking_item_id"]]
        app = item.application
        if item.college_rejected or app.quota_allocation_status in CANCELLED:
            continue
        stored = app.sub_type_preferences or app.scholarship_subtype_list or SUB_TYPES
        order = [norm(c) for c in stored]
        order = [c for c in order if c == "moe_1w"] + [c for c in order if c != "moe_1w"]
        blocked = plan["rejected"].get(app.id, set()) | plan["unreviewed"].get(app.id, set())
        eligible = [c for c in order if c not in blocked]
        expected = eligible[0] if eligible else None
        assert norm(r["sub_type_code"]) == norm(expected), (order, blocked, r)


@settings(max_examples=300, deadline=None)
@given(plan=plans())
def test_renewals_are_planned_first_then_by_rank(plan):
    results, _ = run(plan)
    by_id = {i.id: i for i in plan["items"]}
    keys = [
        (0 if by_id[r["ranking_item_id"]].application.is_renewal else 1, by_id[r["ranking_item_id"]].rank_position)
        for r in results
    ]
    assert keys == sorted(keys)
