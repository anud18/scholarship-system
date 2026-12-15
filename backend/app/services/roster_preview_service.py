"""
造冊學生名單預覽（GET /payment-rosters/preview-students）

The SIS verification for every student is fetched up front, concurrently and from the
Redis SIS cache (``StudentVerificationService.verify_students_cached``); this module
only does the DB-side work (allocation lookup, eligibility rules) and the summary.
"""

import logging
from typing import Any, Dict, List, Mapping, Optional, Tuple

from sqlalchemy import and_
from sqlalchemy.orm import Session

from app.models.application import Application
from app.models.college_review import CollegeRanking, CollegeRankingItem
from app.models.payment_roster import StudentVerificationStatus, verification_status_label
from app.models.scholarship import ScholarshipConfiguration
from app.services.roster_service import RosterService
from app.utils.application_helpers import get_term_count_from_data
from app.utils.bank_account_fields import BANK_ACCOUNT_FIELD_LOOKUP
from app.utils.pii_masking import mask_id_number

logger = logging.getLogger(__name__)


def students_to_verify(applications: List[Application]) -> Dict[str, str]:
    """學號 → 姓名 for every application that has both (the others are excluded as missing data)."""
    students: Dict[str, str] = {}
    for application in applications:
        student_data = application.student_data or {}
        code, name = student_data.get("std_stdcode"), student_data.get("std_cname")
        if code and name:
            students[code] = name
    return students


def load_allocation_map(db: Session, app_ids: List[int], academic_year: int) -> Dict[int, Dict[str, Any]]:
    """application_id → allocated sub-type / consumed config / display year, from same-year rankings."""
    if not app_ids:
        return {}
    alloc_items = (
        db.query(CollegeRankingItem)
        .join(CollegeRanking, CollegeRankingItem.ranking_id == CollegeRanking.id)
        .filter(
            and_(
                CollegeRankingItem.application_id.in_(app_ids),
                CollegeRankingItem.is_allocated.is_(True),
                CollegeRanking.academic_year == academic_year,
            )
        )
        .all()
    )
    # Resolve the display year per allocation: the CONSUMED config's
    # academic_year (borrowing prior-year shared quota shows that year).
    # allocation_config_id NULL ⇒ own requesting config ⇒ this year.
    consumed_ids = {ri.allocation_config_id for ri in alloc_items if ri.allocation_config_id is not None}
    consumed_year_by_id: dict = {}
    if consumed_ids:
        for cid, cyear in (
            db.query(ScholarshipConfiguration.id, ScholarshipConfiguration.academic_year)
            .filter(ScholarshipConfiguration.id.in_(consumed_ids))
            .all()
        ):
            consumed_year_by_id[cid] = cyear
    return {
        ri.application_id: {
            "allocated_sub_type": ri.allocated_sub_type,
            "allocation_config_id": ri.allocation_config_id,
            "allocation_year": (
                consumed_year_by_id.get(ri.allocation_config_id)
                if ri.allocation_config_id is not None
                else academic_year
            ),
        }
        for ri in alloc_items
    }


def _extract_bank_account(application: Application) -> Tuple[str, Optional[str]]:
    """Extract bank account from submitted_form_data. Returns (account, field_name)."""
    form_data = application.submitted_form_data or {}
    form_fields = form_data.get("fields", {})

    for field_name in BANK_ACCOUNT_FIELD_LOOKUP:
        # Check nested structure (schema-compliant)
        if field_name in form_fields and form_fields[field_name].get("value"):
            return str(form_fields[field_name]["value"]), field_name
        # Check flat structure (backward compatibility)
        elif field_name in form_data and form_data.get(field_name):
            return str(form_data[field_name]), field_name

    return "", None


def _new_summary() -> Dict[str, Any]:
    return {
        "total_students": 0,
        "included_count": 0,
        "excluded_count": 0,
        "exclusion_breakdown": {
            "missing_data": 0,
            "verification_failed": 0,
            "rules_failed": 0,
        },
        # 缺少銀行帳戶不排除造冊，僅提醒補件（撥款前仍會擋）
        "missing_bank_account_count": 0,
        "total_amount": 0.0,
        "verification_stats": {
            "verified": 0,
            "api_errors": 0,
            "not_verified": 0,
        },
        "by_college": {},
    }


def _base_student_info(
    application: Application, config: ScholarshipConfiguration, allocation_map: Dict[int, Dict[str, Any]]
) -> Dict[str, Any]:
    student_data = application.student_data or {}
    allocation = allocation_map.get(application.id, {})
    return {
        "application_id": application.id,
        "student_name": student_data.get("std_cname") or "",
        "student_id": student_data.get("std_stdcode") or "",
        # 身分證字號 masked at the response boundary — only the display
        # is needed here, so the full national ID never leaves the server.
        "student_id_number": mask_id_number(student_data.get("std_pid", "")),
        "email": student_data.get("com_email", ""),
        "college": student_data.get("std_academyno", "Unknown"),
        "department": student_data.get("std_depno", ""),
        "term_count": get_term_count_from_data(student_data) or "",
        "sub_type": application.sub_scholarship_type,
        "amount": float(application.amount or config.amount or 0),
        "rank_position": None,
        "backup_info": [],
        "allocated_sub_type": allocation.get("allocated_sub_type"),
        "allocation_config_id": allocation.get("allocation_config_id"),
        "allocation_year": allocation.get("allocation_year"),
        # Validation fields
        "is_included": False,
        "exclusion_reason": None,
        "verification_status": "not_verified",
        "verification_message": None,
        "has_fresh_data": False,
        "is_eligible": True,
        "failed_rules": [],
        "warning_rules": [],
        "has_bank_account": False,
        "bank_account_field": None,
    }


def _apply_verification(
    student_info: Dict[str, Any], verification: Optional[Dict[str, Any]], summary: Dict[str, Any]
) -> Tuple[StudentVerificationStatus, Optional[Dict[str, Any]]]:
    """Record a prefetched verification result; returns (status, fresh SIS data for the rules)."""
    if verification is None:
        summary["verification_stats"]["not_verified"] += 1
        return StudentVerificationStatus.VERIFIED, None

    verification_status = verification.get("status", StudentVerificationStatus.VERIFIED)
    student_info["verification_status"] = verification_status.value
    student_info["verification_message"] = verification.get("message")
    if verification_status == StudentVerificationStatus.API_ERROR:
        summary["verification_stats"]["api_errors"] += 1
        return verification_status, None

    summary["verification_stats"]["verified"] += 1
    fresh_student_data = verification.get("student_info", {})
    student_info["has_fresh_data"] = bool(fresh_student_data)
    return verification_status, fresh_student_data


def _apply_eligibility(
    student_info: Dict[str, Any],
    roster_service: RosterService,
    application: Application,
    academic_year: int,
    period_label: str,
    fresh_student_data: Optional[Dict[str, Any]],
) -> None:
    try:
        eligibility_result = roster_service._validate_student_eligibility(
            application, academic_year, period_label, fresh_api_data=fresh_student_data
        )
        student_info["is_eligible"] = eligibility_result.get("is_eligible", True)
        student_info["failed_rules"] = eligibility_result.get("failed_rules", [])
        student_info["warning_rules"] = eligibility_result.get("warning_rules", [])
    except Exception:
        logger.warning(f"Eligibility validation failed for application {application.id}", exc_info=True)
        student_info["is_eligible"] = True  # Don't exclude on validation error


def _decide_inclusion(
    student_info: Dict[str, Any], verification_status: StudentVerificationStatus, summary: Dict[str, Any]
) -> None:
    if verification_status != StudentVerificationStatus.VERIFIED:
        student_info["is_included"] = False
        student_info["exclusion_reason"] = f"學籍驗證未通過：{verification_status_label(verification_status)}"
        summary["exclusion_breakdown"]["verification_failed"] += 1
    elif not student_info["is_eligible"]:
        student_info["is_included"] = False
        student_info["exclusion_reason"] = f"不符合獎學金規則: {'; '.join(student_info['failed_rules'])}"
        summary["exclusion_breakdown"]["rules_failed"] += 1
    else:
        student_info["is_included"] = True


def _tally_inclusion(student_info: Dict[str, Any], summary: Dict[str, Any]) -> None:
    college = student_info["college"]
    by_college = summary["by_college"].setdefault(college, {"included": 0, "excluded": 0, "total_amount": 0.0})

    if not student_info["is_included"]:
        summary["excluded_count"] += 1
        by_college["excluded"] += 1
        return

    # 只統計「仍列入造冊」但缺帳戶的學生 — 這個數字驅動前端的補件提醒，
    # 被其他原因排除者不需補件，不應計入
    if not student_info["has_bank_account"]:
        summary["missing_bank_account_count"] += 1
    summary["included_count"] += 1
    summary["total_amount"] += student_info["amount"]
    by_college["included"] += 1
    by_college["total_amount"] += student_info["amount"]


def build_preview_students(
    roster_service: RosterService,
    config: ScholarshipConfiguration,
    applications: List[Application],
    allocation_map: Dict[int, Dict[str, Any]],
    verifications: Optional[Mapping[str, Dict[str, Any]]],
    academic_year: int,
    period_label: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Validate each application → (students, summary).

    ``verifications`` is 學號 → prefetched verification result, or None when
    學籍驗證 is disabled for this preview.
    """
    students: List[Dict[str, Any]] = []
    summary = _new_summary()

    for application in applications:
        student_info = _base_student_info(application, config, allocation_map)
        summary["total_students"] += 1

        # Validation Step 1: Check basic student data
        if not student_info["student_id"] or not student_info["student_name"]:
            student_info["exclusion_reason"] = "缺少學生基本資料（學號或姓名）"
            summary["excluded_count"] += 1
            summary["exclusion_breakdown"]["missing_data"] += 1
            students.append(student_info)
            continue

        # Validation Step 2: Student verification (prefetched)
        verification = None if verifications is None else verifications.get(student_info["student_id"])
        verification_status, fresh_student_data = _apply_verification(student_info, verification, summary)

        # Validation Step 3: Eligibility rules validation
        _apply_eligibility(student_info, roster_service, application, academic_year, period_label, fresh_student_data)

        # Validation Step 4: Bank account check（僅提醒，不影響納入與否）
        bank_account, field_name = _extract_bank_account(application)
        student_info["has_bank_account"] = bool(bank_account)
        student_info["bank_account_field"] = field_name

        # Validation Step 5: Final inclusion decision
        _decide_inclusion(student_info, verification_status, summary)
        _tally_inclusion(student_info, summary)
        students.append(student_info)

    return students, summary
