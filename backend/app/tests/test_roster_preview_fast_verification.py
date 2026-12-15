"""造冊學生名單預覽 performance path.

- ``StudentVerificationService.verify_students_cached`` verifies every student
  concurrently through the Redis-cached ``StudentService`` instead of one
  sequential live SIS call per student (prod: 343 students took 7-27s).
- ``build_preview_students`` consumes those prefetched results.
- ``RosterService._get_scholarship_rules`` is memoized per service instance.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.models.payment_roster import StudentVerificationStatus
from app.services import student_verification_service as svs_module
from app.services.roster_preview_service import build_preview_students, students_to_verify
from app.services.roster_service import RosterService
from app.services.student_verification_service import StudentVerificationService


class _FakeStudentService:
    """Stands in for StudentService: per-學號 record / None / exception, with concurrency tracking."""

    def __init__(self, answers, api_enabled=True, delay=0.0):
        self.answers = answers
        self.api_enabled = api_enabled
        self.delay = delay
        self.in_flight = 0
        self.max_in_flight = 0
        self.calls = []

    async def get_student_basic_info(self, student_code, **kwargs):
        self.calls.append(student_code)
        self.kwargs = kwargs
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(self.delay)
            answer = self.answers[student_code]
            if isinstance(answer, Exception):
                raise answer
            return answer
        finally:
            self.in_flight -= 1


def _use_fake(monkeypatch, fake):
    monkeypatch.setattr(svs_module, "StudentService", lambda: fake)


def _record(code, status=1, title="在學"):
    return {"std_stdcode": code, "std_cname": "測試生", "std_studingstatus": status, "mgd_title": title}


# ─── verify_students_cached ─────────────────────────────────────────


async def test_batch_maps_records_none_and_errors(monkeypatch):
    fake = _FakeStudentService(
        {
            "S1": _record("S1"),
            "S2": _record("S2", status=4, title="休學"),
            "S3": None,
            "S4": RuntimeError("SIS down"),
        }
    )
    _use_fake(monkeypatch, fake)

    results = await StudentVerificationService().verify_students_cached(
        {"S1": "甲", "S2": "乙", "S3": "丙", "S4": "丁"}
    )

    assert results["S1"]["status"] == StudentVerificationStatus.VERIFIED
    assert results["S1"]["student_info"]["std_studingstatus"] == 1
    assert results["S2"]["status"] == StudentVerificationStatus.SUSPENDED
    assert results["S3"]["status"] == StudentVerificationStatus.NOT_FOUND
    # A SIS failure is an API error for that student, never a guessed status.
    assert results["S4"]["status"] == StudentVerificationStatus.API_ERROR
    assert "SIS down" in results["S4"]["message"]


async def test_batch_runs_concurrently_but_bounded(monkeypatch):
    codes = [f"S{i}" for i in range(40)]
    fake = _FakeStudentService({code: _record(code) for code in codes}, delay=0.01)
    _use_fake(monkeypatch, fake)

    results = await StudentVerificationService().verify_students_cached({code: "名" for code in codes})

    assert set(results) == set(codes)
    assert sorted(fake.calls) == sorted(codes)
    assert 1 < fake.max_in_flight <= svs_module.BATCH_VERIFICATION_CONCURRENCY


async def test_batch_reads_cache_in_one_go_and_fetches_only_misses(monkeypatch):
    requested_keys = []

    async def fake_cached_records(keys):
        requested_keys.append(list(keys))
        return {svs_module.basic_key("S1"): _record("S1"), svs_module.basic_key("S2"): None}

    monkeypatch.setattr(svs_module, "get_cached_records", fake_cached_records)
    fake = _FakeStudentService({"S3": _record("S3", status=11, title="畢業")})
    _use_fake(monkeypatch, fake)

    results = await StudentVerificationService().verify_students_cached({"S1": "甲", "S2": "乙", "S3": "丙"})

    assert len(requested_keys) == 1 and len(requested_keys[0]) == 3
    assert fake.calls == ["S3"]  # cache hits (incl. a cached empty answer) never reach SIS
    # the miss is fetched live (refilling the cache); an unexpected SIS answer must raise, not read as 查無
    assert fake.kwargs == {"fresh": True, "raise_unexpected": True}
    assert results["S1"]["status"] == StudentVerificationStatus.VERIFIED
    assert results["S2"]["status"] == StudentVerificationStatus.NOT_FOUND
    assert results["S3"]["status"] == StudentVerificationStatus.GRADUATED


async def test_concurrency_cap_is_shared_across_simultaneous_previews(monkeypatch):
    codes_a = [f"A{i}" for i in range(25)]
    codes_b = [f"B{i}" for i in range(25)]
    fake = _FakeStudentService({code: _record(code) for code in codes_a + codes_b}, delay=0.01)
    _use_fake(monkeypatch, fake)

    await asyncio.gather(
        StudentVerificationService().verify_students_cached({code: "名" for code in codes_a}),
        StudentVerificationService().verify_students_cached({code: "名" for code in codes_b}),
    )

    assert len(fake.calls) == 50
    assert fake.max_in_flight == svs_module.BATCH_VERIFICATION_CONCURRENCY


async def test_batch_reports_disabled_sis_as_api_error(monkeypatch):
    fake = _FakeStudentService({}, api_enabled=False)
    _use_fake(monkeypatch, fake)

    results = await StudentVerificationService().verify_students_cached({"S1": "甲"})

    assert results["S1"]["status"] == StudentVerificationStatus.API_ERROR
    assert fake.calls == []


async def test_batch_strips_academy_provenance_key(monkeypatch):
    record = {**_record("S1"), svs_module.ORIGINAL_ACADEMY_CODES_KEY: {"std_academyno": "Y"}}
    _use_fake(monkeypatch, _FakeStudentService({"S1": record}))

    results = await StudentVerificationService().verify_students_cached({"S1": "甲"})

    assert svs_module.ORIGINAL_ACADEMY_CODES_KEY not in results["S1"]["student_info"]


# ─── build_preview_students ─────────────────────────────────────────


def _application(app_id, code, name="測試生", college="E", amount=1000, bank=True):
    fields = {"account_number": {"value": "0001234"}} if bank else {}
    return SimpleNamespace(
        id=app_id,
        student_data={"std_stdcode": code, "std_cname": name, "std_academyno": college} if code else {},
        submitted_form_data={"fields": fields},
        sub_scholarship_type="nstc",
        amount=amount,
    )


def _roster_service(eligible=True):
    service = MagicMock()
    service._validate_student_eligibility.return_value = {
        "is_eligible": eligible,
        "failed_rules": [] if eligible else ["GPA 不足"],
        "warning_rules": [],
    }
    return service


def _verified(code):
    return {"status": StudentVerificationStatus.VERIFIED, "message": "ok", "student_info": {"std_stdcode": code}}


def _build(applications, verifications, roster_service=None):
    return build_preview_students(
        roster_service or _roster_service(),
        SimpleNamespace(amount=0),
        applications,
        {},
        verifications,
        115,
        "115-annual",
    )


def test_students_to_verify_skips_incomplete_rows():
    apps = [_application(1, "S1"), _application(2, None), _application(3, "S3", name="")]
    assert students_to_verify(apps) == {"S1": "測試生"}


def test_preview_includes_verified_and_excludes_failed_verification():
    apps = [_application(1, "S1"), _application(2, "S2", bank=False), _application(3, "S3")]
    verifications = {
        "S1": _verified("S1"),
        "S2": _verified("S2"),
        "S3": {"status": StudentVerificationStatus.API_ERROR, "message": "boom", "student_info": {}},
    }

    students, summary = _build(apps, verifications)

    assert [s["is_included"] for s in students] == [True, True, False]
    assert students[0]["has_fresh_data"] is True
    assert students[2]["exclusion_reason"].startswith("學籍驗證未通過")
    assert summary["included_count"] == 2
    assert summary["excluded_count"] == 1
    assert summary["total_amount"] == 2000
    assert summary["missing_bank_account_count"] == 1
    assert summary["verification_stats"] == {"verified": 2, "api_errors": 1, "not_verified": 0}
    assert summary["by_college"]["E"] == {"included": 2, "excluded": 1, "total_amount": 2000.0}


def test_preview_passes_fresh_sis_data_to_rules_and_excludes_on_rule_failure():
    roster_service = _roster_service(eligible=False)

    students, summary = _build([_application(1, "S1")], {"S1": _verified("S1")}, roster_service)

    kwargs = roster_service._validate_student_eligibility.call_args.kwargs
    assert kwargs["fresh_api_data"] == {"std_stdcode": "S1"}
    assert students[0]["is_included"] is False
    assert summary["exclusion_breakdown"]["rules_failed"] == 1


def test_preview_without_verification_counts_not_verified():
    students, summary = _build([_application(1, "S1")], None)

    assert students[0]["is_included"] is True
    assert students[0]["verification_status"] == "not_verified"
    assert summary["verification_stats"]["not_verified"] == 1


def test_preview_missing_student_data_is_excluded():
    students, summary = _build([_application(1, None)], {})

    assert students[0]["is_included"] is False
    assert summary["exclusion_breakdown"]["missing_data"] == 1
    assert summary["by_college"] == {}


# ─── rule memoization ───────────────────────────────────────────────


def test_scholarship_rules_queried_once_per_key():
    db = MagicMock()
    db.query.return_value.filter.return_value.order_by.return_value.all.return_value = ["rule"]
    service = RosterService(db)

    for _ in range(5):
        assert service._get_scholarship_rules(1, 115, "115-annual", "nstc") == ["rule"]
    service._get_scholarship_rules(1, 115, "115-annual", "moe_1w")

    assert db.query.call_count == 2


@pytest.mark.parametrize("period_label", ["115-H1", "115-09"])
def test_scholarship_rules_cache_key_includes_semester(period_label):
    db = MagicMock()
    db.query.return_value.filter.return_value.order_by.return_value.all.return_value = []
    service = RosterService(db)

    service._get_scholarship_rules(1, 115, period_label, None)
    service._get_scholarship_rules(1, 115, "115-H2", None)

    assert db.query.call_count == 2
