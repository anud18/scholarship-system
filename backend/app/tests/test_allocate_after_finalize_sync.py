"""A 核配 saved after 確認分發 must be carried onto the application at once (#1549).

Before the fix, allocate() only wrote the ranking item. On a ranking that was
already finalized (distribution_executed) that left:
  - a newly ticked student in the 分發結果名單 while the application still read
    審批中 + 配額已分發, until someone re-ran 確認分發;
  - an unticked, previously funded student still reading 已核准.

Now allocate() re-applies finalize's per-item outcome (the shared
_apply_distribution_outcome) to every saved row of a finalized ranking whose
application drifted, and an unticked previously-funded application goes back
to 審批中 (under_review).
"""

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.application import Application
from app.models.college_review import CollegeRanking, CollegeRankingItem
from app.models.enums import ApplicationStatus, ReviewStage, Semester
from app.models.scholarship import ScholarshipConfiguration, ScholarshipType
from app.models.user import User, UserRole, UserType
from app.services.manual_distribution_service import ManualDistributionService

YEAR = 115
SEM = Semester.yearly.value


def _status(app: Application) -> str:
    return getattr(app.status, "value", app.status)


@pytest_asyncio.fixture
async def world(db: AsyncSession):
    """One finalized ranking with two students (A, B) on config `cfg`.

    No professor step (requires_professor_recommendation=False) so only the
    sync behaviour is under test, not the review gates.
    """
    sch = ScholarshipType(code="sync_phd", name="Sync PhD", description="x")
    db.add(sch)
    await db.commit()
    await db.refresh(sch)

    cfg = ScholarshipConfiguration(
        scholarship_type_id=sch.id,
        academic_year=YEAR,
        semester=SEM,
        config_name="sync115",
        config_code="sync_115",
        amount=30000,
        currency="TWD",
        is_active=True,
        has_college_quota=True,
        quotas={"nstc": {"E": 5}, "moe_1w": {"E": 5}},
        requires_professor_recommendation=False,
    )
    db.add(cfg)
    await db.commit()
    await db.refresh(cfg)

    apps = []
    for tag in ("a", "b"):
        user = User(
            nycu_id=f"sync_{tag}",
            name=f"Sync {tag}",
            email=f"sync_{tag}@u.edu",
            user_type=UserType.student,
            role=UserRole.student,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        app = Application(
            app_id=f"APP-115-0-SYNC{tag.upper()}",
            user_id=user.id,
            scholarship_type_id=sch.id,
            scholarship_configuration_id=cfg.id,
            sub_type_selection_mode="multiple",
            scholarship_subtype_list=["nstc", "moe_1w"],
            sub_scholarship_type="nstc",
            academic_year=YEAR,
            semester=SEM,
            status=ApplicationStatus.under_review,
            review_stage=ReviewStage.college_ranked,
            is_renewal=False,
            agree_terms=True,
            student_data={"std_academyno": "E"},
        )
        db.add(app)
        await db.commit()
        await db.refresh(app)
        apps.append(app)

    ranking = CollegeRanking(
        scholarship_type_id=sch.id,
        sub_type_code="default",
        academic_year=YEAR,
        semester=SEM,
        is_finalized=True,
        ranking_status="finalized",
    )
    db.add(ranking)
    await db.commit()
    await db.refresh(ranking)

    items = []
    for pos, app in enumerate(apps, start=1):
        item = CollegeRankingItem(
            ranking_id=ranking.id, application_id=app.id, rank_position=pos, is_allocated=False, status="ranked"
        )
        db.add(item)
        items.append(item)
    await db.commit()
    for item in items:
        await db.refresh(item)

    svc = ManualDistributionService(db)
    # A funded, B not; then 確認分發.
    await svc.allocate(
        sch.id, YEAR, SEM, [{"ranking_item_id": items[0].id, "sub_type_code": "moe_1w"}], admin_user_id=1
    )
    await svc.finalize(sch.id, YEAR, SEM, admin_user_id=1)
    await db.commit()

    # Plain ints: tests call db.expire_all(), after which reading .id off these
    # ORM objects would lazy-load outside the greenlet (MissingGreenlet).
    return {
        "svc": svc,
        "sch_id": sch.id,
        "cfg_id": cfg.id,
        "ranking_id": ranking.id,
        "app_a_id": apps[0].id,
        "app_b_id": apps[1].id,
        "item_a_id": items[0].id,
        "item_b_id": items[1].id,
    }


async def _reload(db: AsyncSession, app_id: int) -> Application:
    db.expire_all()
    return (await db.execute(select(Application).where(Application.id == app_id))).scalar_one()


@pytest.mark.asyncio
async def test_baseline_after_finalize(db: AsyncSession, world):
    # _reload expires the session, so assert on each row before loading the next.
    a = await _reload(db, world["app_a_id"])
    assert _status(a) == "approved" and a.quota_allocation_status == "allocated"
    b = await _reload(db, world["app_b_id"])
    # #45: never-funded B keeps its status, only the quota outcome is recorded.
    assert _status(b) == "under_review" and b.quota_allocation_status == "rejected"


@pytest.mark.asyncio
async def test_tick_after_finalize_approves_immediately(db: AsyncSession, world):
    """現象 A: the student must not sit in 審批中 while listed as allocated."""
    result = await world["svc"].allocate(
        world["sch_id"],
        YEAR,
        SEM,
        [{"ranking_item_id": world["item_b_id"], "sub_type_code": "nstc"}],
        admin_user_id=1,
    )
    await db.commit()

    assert result["synced"]["approved"] == 1
    b = await _reload(db, world["app_b_id"])
    assert _status(b) == "approved"
    assert b.quota_allocation_status == "allocated"
    assert b.sub_scholarship_type == "nstc"
    assert b.approved_at is not None
    assert getattr(b.review_stage, "value", b.review_stage) == ReviewStage.quota_distributed.value

    db.expire_all()
    ranking = (await db.execute(select(CollegeRanking).where(CollegeRanking.id == world["ranking_id"]))).scalar_one()
    assert ranking.allocated_count == 2


@pytest.mark.asyncio
async def test_untick_funded_after_finalize_reverts_to_under_review(db: AsyncSession, world):
    """現象 B: removing the 核配 of an approved student sends them back to 審批中."""
    result = await world["svc"].allocate(
        world["sch_id"],
        YEAR,
        SEM,
        [{"ranking_item_id": world["item_a_id"], "sub_type_code": None}],
        admin_user_id=1,
    )
    await db.commit()

    assert result["synced"]["reverted"] == 1
    a = await _reload(db, world["app_a_id"])
    assert _status(a) == "under_review"
    assert a.quota_allocation_status == "rejected"
    assert a.approved_at is None
    assert a.allocation_config_id is None
    # Back to the student's own pick (first entry of the applied list).
    assert a.sub_scholarship_type == "nstc"

    db.expire_all()
    ranking = (await db.execute(select(CollegeRanking).where(CollegeRanking.id == world["ranking_id"]))).scalar_one()
    assert ranking.allocated_count == 0


@pytest.mark.asyncio
async def test_changing_sub_type_after_finalize_keeps_approved(db: AsyncSession, world):
    await world["svc"].allocate(
        world["sch_id"],
        YEAR,
        SEM,
        [{"ranking_item_id": world["item_a_id"], "sub_type_code": "nstc"}],
        admin_user_id=1,
    )
    await db.commit()

    a = await _reload(db, world["app_a_id"])
    assert _status(a) == "approved"
    assert a.quota_allocation_status == "allocated"
    assert a.sub_scholarship_type == "nstc"


@pytest.mark.asyncio
async def test_unchanged_rows_are_not_restamped(db: AsyncSession, world):
    """The grid posts every row on save; an in-sync funded row keeps its approved_at."""
    before = (await _reload(db, world["app_a_id"])).approved_at
    result = await world["svc"].allocate(
        world["sch_id"],
        YEAR,
        SEM,
        [
            {"ranking_item_id": world["item_a_id"], "sub_type_code": "moe_1w"},
            {"ranking_item_id": world["item_b_id"], "sub_type_code": None},
        ],
        admin_user_id=1,
    )
    await db.commit()

    assert result["synced"] == {"approved": 0, "reverted": 0, "rejected": 0}
    a = await _reload(db, world["app_a_id"])
    assert a.approved_at == before


@pytest.mark.asyncio
async def test_drifted_row_is_repaired_by_a_plain_save(db: AsyncSession, world):
    """Rows saved after 確認分發 before this fix (item allocated, application
    still 審批中) are repaired by the next save, without a re-finalize."""
    item_b = (
        await db.execute(select(CollegeRankingItem).where(CollegeRankingItem.id == world["item_b_id"]))
    ).scalar_one()
    item_b.is_allocated = True
    item_b.allocated_sub_type = "nstc"
    item_b.allocation_config_id = world["cfg_id"]
    item_b.status = "allocated"
    await db.commit()

    result = await world["svc"].allocate(
        world["sch_id"],
        YEAR,
        SEM,
        [{"ranking_item_id": world["item_b_id"], "sub_type_code": "nstc"}],
        admin_user_id=1,
    )
    await db.commit()

    assert result["synced"]["approved"] == 1
    b = await _reload(db, world["app_b_id"])
    assert _status(b) == "approved"


@pytest.mark.asyncio
async def test_save_before_finalize_does_not_touch_applications(db: AsyncSession, world):
    ranking = (await db.execute(select(CollegeRanking).where(CollegeRanking.id == world["ranking_id"]))).scalar_one()
    ranking.distribution_executed = False
    await db.commit()

    result = await world["svc"].allocate(
        world["sch_id"],
        YEAR,
        SEM,
        [{"ranking_item_id": world["item_b_id"], "sub_type_code": "nstc"}],
        admin_user_id=1,
    )
    await db.commit()

    assert result["synced"] == {"approved": 0, "reverted": 0, "rejected": 0}
    b = await _reload(db, world["app_b_id"])
    assert _status(b) == "under_review"
    assert b.quota_allocation_status == "rejected"


@pytest.mark.asyncio
async def test_refinalize_reverts_a_previously_funded_unticked_row(db: AsyncSession, world):
    """Legacy data: a funded row unticked while allocate still skipped the sync
    is corrected by the next 確認分發 too (same shared outcome)."""
    item_a = (
        await db.execute(select(CollegeRankingItem).where(CollegeRankingItem.id == world["item_a_id"]))
    ).scalar_one()
    item_a.is_allocated = False
    item_a.allocated_sub_type = None
    item_a.allocation_config_id = None
    await db.commit()

    out = await world["svc"].finalize(world["sch_id"], YEAR, SEM, admin_user_id=1)
    await db.commit()

    assert out["approved_count"] == 0
    a = await _reload(db, world["app_a_id"])
    assert _status(a) == "under_review"
    assert a.quota_allocation_status == "rejected"
