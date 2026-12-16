"""Shared application-construction helpers.

Single source of truth for logic used by BOTH the student self-submission
path (ApplicationService) and the batch import path (BatchImportService).
Any submitted-application field rule that must stay identical across the
two paths belongs here — that is the module's only admission criterion.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Collection, Dict, List, Mapping, Optional

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.application import Application
from app.models.application_sequence import ApplicationSequence
from app.models.enums import PROFESSOR_ACTIONABLE_APPLICATION_STATUSES, ApplicationStatus, ReviewStage
from app.models.scholarship import ScholarshipConfiguration, ScholarshipSubTypeConfig
from app.models.user import User, UserRole
from app.models.user_profile import UserProfile
from app.utils.i18n import ScholarshipI18n

logger = logging.getLogger(__name__)

# Mirrors FORCED_FIRST_PREFERENCE in
# frontend/components/student-wizard/steps/ScholarshipApplicationStep.tsx:
# the manual preference-ordering UI is hidden; MOE (moe_1w) is always the
# first preference when selected alongside other sub-types.
FORCED_FIRST_PREFERENCE = "moe_1w"


def derive_sub_scholarship_type(scholarship_subtype_list: Optional[List[str]]) -> str:
    """Derive the denormalized scalar `sub_scholarship_type` from the selected
    sub-type list: first entry wins, normalized to lowercase; empty → "general".
    """
    if scholarship_subtype_list:
        return scholarship_subtype_list[0].lower()
    return "general"


def validate_sub_type_for_submission(scholarship, sub_scholarship_type: Optional[str]) -> None:
    """Reject the synthetic "general" category on submission for scholarships
    that define real sub-types, and arbitrary sub-types for scholarships that
    define none. Comparison is case-insensitive.
    """
    if scholarship is None:
        return
    real_sub_types = [st.lower() for st in (scholarship.sub_type_list or []) if st and st.lower() != "general"]
    normalized = (sub_scholarship_type or "general").lower()
    if real_sub_types:
        if normalized not in real_sub_types:
            raise ValidationError("此獎學金需選擇申請類別（" + "、".join(real_sub_types) + "），不可使用通用類別")
    elif normalized != "general":
        raise ValidationError("此獎學金不提供申請類別選擇，不可指定子類別")


async def ensure_sub_types_open(
    db: AsyncSession, config: ScholarshipConfiguration, sub_types: Optional[List[str]]
) -> None:
    """Reject a new (一般) application that selects a sub-type the admin has not opened this round."""
    closed = [code for code in sub_types or [] if not config.is_sub_type_open(code)]
    if not closed:
        return
    rows = await db.execute(
        select(ScholarshipSubTypeConfig.sub_type_code, ScholarshipSubTypeConfig.name).where(
            ScholarshipSubTypeConfig.scholarship_type_id == config.scholarship_type_id
        )
    )
    names = {code.strip().lower(): name for code, name in rows.all()}
    label = "、".join(names.get(code.strip().lower(), code) for code in closed)
    raise ValidationError(f"{label} 本次未開放申請，請取消勾選")


def order_sub_type_preferences(sub_types: List[str]) -> List[str]:
    """Order a selected sub-type list the way the student wizard does:
    FORCED_FIRST_PREFERENCE (moe_1w) leads when present; the rest keep
    their given order. Matched case/whitespace-insensitively (stored lists are
    free-form strings) and the original spelling is kept. Returns a new list.
    """

    def _is_forced(st: Optional[str]) -> bool:
        return (st or "").lower().strip() == FORCED_FIRST_PREFERENCE

    return [st for st in sub_types if _is_forced(st)] + [st for st in sub_types if not _is_forced(st)]


def build_submitted_application_values(scholarship, config) -> Dict[str, Any]:
    """Field values every application must carry the moment it is submitted,
    regardless of which path created it.
    """
    return {
        "status": ApplicationStatus.submitted.value,
        "status_name": ScholarshipI18n.get_application_status_text(ApplicationStatus.submitted.value),
        "review_stage": ReviewStage.student_submitted.value,
        "submitted_at": datetime.now(timezone.utc),
        "amount": config.amount,
        "scholarship_name": config.config_name or scholarship.name,
    }


async def lock_application_sequence(db: AsyncSession, academic_year: int, semester) -> ApplicationSequence:
    """Row-lock (creating if needed) the app-id sequence of one academic period.

    The lock lasts until the caller's transaction ends and blocks online submissions
    for that period, so do slow work (SIS lookups) before taking it.
    """
    if semester is None:
        semester = "yearly"
    if hasattr(semester, "value"):
        semester = semester.value

    stmt = (
        select(ApplicationSequence)
        .where(
            and_(
                ApplicationSequence.academic_year == academic_year,
                ApplicationSequence.semester == semester,
            )
        )
        .with_for_update()
    )
    result = await db.execute(stmt)
    sequence = result.scalar_one_or_none()

    if not sequence:
        sequence = ApplicationSequence(academic_year=academic_year, semester=semester, last_sequence=0)
        db.add(sequence)
        await db.flush()

    return sequence


def next_app_id(sequence: ApplicationSequence, *, suffix: str = "") -> str:
    """Consume the next number of a sequence locked by :func:`lock_application_sequence`.

    Format: APP-{academic_year}-{semester_code}-{sequence:05d}{suffix}
    """
    sequence.last_sequence += 1
    app_id = ApplicationSequence.format_app_id(sequence.academic_year, sequence.semester, sequence.last_sequence)
    return f"{app_id}{suffix}"


async def generate_app_id(db: AsyncSession, academic_year: int, semester) -> str:
    """Generate one sequential application ID, committing to release the sequence lock.

    Imports create many applications in one transaction: they lock the sequence once
    and call :func:`next_app_id` per row instead.
    """
    sequence = await lock_application_sequence(db, academic_year, semester)
    app_id = next_app_id(sequence)
    await db.commit()
    return app_id


async def find_professors_by_nycu_ids(db: AsyncSession, nycu_ids: Collection[str]) -> Dict[str, User]:
    """{advisor 人事代號: the professor account it names}; unmatched ids are absent."""
    # 人事代號 is entered uppercased, but account nycu_ids may not be. users.nycu_id
    # is unique only case-sensitively, so prefer an exact match and never let two
    # case-variant accounts raise MultipleResultsFound mid-submit.
    wanted = set(nycu_ids)
    if not wanted:
        return {}
    stmt = (
        select(User)
        .where(func.upper(User.nycu_id).in_({nycu_id.upper() for nycu_id in wanted}), User.role == UserRole.professor)
        .order_by(User.id)
    )
    accounts = (await db.execute(stmt)).scalars().all()
    exact = {account.nycu_id: account for account in accounts}
    # Reversed so the lowest id wins among case variants.
    by_upper = {account.nycu_id.upper(): account for account in reversed(accounts)}
    matches = {nycu_id: exact.get(nycu_id) or by_upper.get(nycu_id.upper()) for nycu_id in wanted}
    return {nycu_id: account for nycu_id, account in matches.items() if account is not None}


async def find_professor_by_nycu_id(db: AsyncSession, nycu_id: str) -> Optional[User]:
    """The professor account a student's advisor 人事代號 names, or None."""
    return (await find_professors_by_nycu_ids(db, [nycu_id])).get(nycu_id)


async def assign_professor_from_profile(
    db: AsyncSession,
    application,
    user_id: int,
    profile: Optional[UserProfile] = None,
    professors: Optional[Mapping[str, User]] = None,
) -> Optional[User]:
    """Auto-assign the reviewing professor from the student's UserProfile.

    Looks up UserProfile.advisor_nycu_id and matches a User with
    role=professor. Returns the professor User or None. Never overwrites
    an already-assigned professor_id. Pass `profile` when the caller has
    already loaded it to skip the redundant SELECT, and `professors` (from
    :func:`find_professors_by_nycu_ids`) when assigning a whole batch.
    """
    if getattr(application, "professor_id", None):
        return None

    if profile is None:
        profile_stmt = select(UserProfile).where(UserProfile.user_id == user_id)
        profile_result = await db.execute(profile_stmt)
        profile = profile_result.scalar_one_or_none()
        # The caller never saw this profile, so its prefetch cannot cover the advisor.
        professors = None

    if not profile or not profile.advisor_nycu_id:
        return None

    if professors is None:
        professors = await find_professors_by_nycu_ids(db, [profile.advisor_nycu_id])
    professor = professors.get(profile.advisor_nycu_id)
    if professor:
        application.professor_id = professor.id
        logger.info(
            "Auto-assigned professor %s to application %s",
            professor.id,
            getattr(application, "app_id", "?"),
        )
    return professor


async def backfill_professor_assignments(db: AsyncSession, professor: Optional[User]) -> int:
    """Claim applications left unassigned because this professor had no account yet.

    :func:`assign_professor_from_profile` runs at submission time and can only
    match an advisor who ALREADY exists as a ``role=professor`` User. When a
    student names an advisor who has never signed in, the application is stored
    with ``professor_id IS NULL`` and never reaches anybody's review queue.

    This repairs those rows the moment the advisor does get an account. It is
    idempotent (already-assigned rows are excluded by ``professor_id IS NULL``),
    so it is safe to run on every professor login and on every professor queue
    load — see the two call sites:

    - :meth:`PortalSSOService.process_portal_login` — first SSO login / any
      later login, right after the account is created or its role is updated.
    - :meth:`ApplicationService.get_professor_applications_paginated` and
      :meth:`ApplicationService.get_professor_review_stats` — fallback for
      professor accounts created outside the SSO path (admin-created,
      pre-authorized) and for advisors named AFTER the professor's first login.

    Assignment (rather than a read-only ``advisor_nycu_id`` join in the queue
    query) is deliberate: every downstream authorization check — opening the
    application, submitting a review, updating it — compares
    ``application.professor_id`` against the caller. A row merely *shown* in the
    queue without being assigned would 403 on the very next click.

    Only rows the professor can still ACT on are claimed. The queue's 待審核
    bucket is "assigned to me and I have not reviewed" with no further gate,
    while ``can_professor_submit_review`` refuses anything outside its status
    and time window — so every row claimed here that the review endpoint would
    refuse is a row parked in 待審核 forever with a 403 on every attempt to
    clear it. Four exclusions, all deliberate:

    - Drafts: they get their professor at submission time from the profile as it
      reads *then*, so pre-assigning one would pin a stale advisor if the
      student edits their profile before submitting.
    - Already-decided applications (approved / partial_approved / rejected) —
      :data:`PROFESSOR_ACTIONABLE_APPLICATION_STATUSES`, not the wider listing
      set.
    - Configurations without a professor stage (``requires_professor_recommendation``
      for initial applications, ``renewal_requires_professor_review`` for
      renewals — the same predicate the professor queue filters on). The
      dashboard badge does NOT apply that filter, so a claimed row on such a
      configuration would count as 1 待審核 that the list never shows.
    - Configurations whose professor review window has already closed. The
      window ``can_professor_submit_review`` enforces is application_start_date →
      professor_review_end (renewal_professor_review_start/_end for renewals),
      skipped when either bound is NULL; a future start is fine, the row simply
      becomes actionable later.

    Returns the number of applications claimed.
    """
    if professor is None or not professor.id or not professor.nycu_id:
        return 0

    # Compare against enum AND its .value: a SQLite-loaded (or hand-built) User
    # can carry the raw string, and a bare `!= UserRole.professor` would then
    # silently skip a real professor.
    if professor.role not in (UserRole.professor, UserRole.professor.value):
        return 0

    advisee_user_ids = select(UserProfile.user_id).where(
        func.upper(UserProfile.advisor_nycu_id) == professor.nycu_id.upper()
    )

    # Configurations on which an application of each kind is professor-actionable:
    # the workflow has a professor stage and its review window has not closed.
    # Mirrors the professor queue's config predicate
    # (ApplicationService.get_professor_applications_paginated) plus the time
    # gate of ApplicationService.can_professor_submit_review.
    now = datetime.now(timezone.utc)
    initial_actionable_configs = select(ScholarshipConfiguration.id).where(
        ScholarshipConfiguration.requires_professor_recommendation.is_(True),
        or_(
            ScholarshipConfiguration.application_start_date.is_(None),
            ScholarshipConfiguration.professor_review_end.is_(None),
            ScholarshipConfiguration.professor_review_end >= now,
        ),
    )
    renewal_actionable_configs = select(ScholarshipConfiguration.id).where(
        ScholarshipConfiguration.renewal_requires_professor_review.is_(True),
        or_(
            ScholarshipConfiguration.renewal_professor_review_start.is_(None),
            ScholarshipConfiguration.renewal_professor_review_end.is_(None),
            ScholarshipConfiguration.renewal_professor_review_end >= now,
        ),
    )

    # synchronize_session=False: both call sites run this before loading any
    # Application into the session, so there is nothing in the identity map to
    # go stale, and skipping the sync avoids an extra round trip.
    stmt = (
        update(Application)
        .where(
            Application.professor_id.is_(None),
            Application.deleted_at.is_(None),  # never resurface a soft-deleted application
            Application.status.in_(PROFESSOR_ACTIONABLE_APPLICATION_STATUSES),
            Application.user_id.in_(advisee_user_ids),
            or_(
                and_(
                    Application.is_renewal.is_(False),
                    Application.scholarship_configuration_id.in_(initial_actionable_configs),
                ),
                and_(
                    Application.is_renewal.is_(True),
                    Application.scholarship_configuration_id.in_(renewal_actionable_configs),
                ),
            ),
        )
        .values(professor_id=professor.id)
        .execution_options(synchronize_session=False)
    )
    result = await db.execute(stmt)
    claimed = result.rowcount or 0

    if claimed:
        logger.info(
            "Backfilled %s unassigned application(s) to professor %s (nycu_id=%s)",
            claimed,
            professor.id,
            professor.nycu_id,
        )
    return claimed
