"""Pin: per-student work in bulk paths must not issue one SELECT per student.

Each test runs the same operation for a small and a large batch and requires the
same number of SELECTs. Writes are not counted: one INSERT/UPDATE per row is expected.
"""

from contextlib import contextmanager
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy import event, select

from app.api.v1.endpoints.admin._helpers import require_super_admin
from app.api.v1.endpoints.admin.rules import get_rule_templates
from app.core.exceptions import BatchImportError, NotFoundError, ServiceUnavailableError
from app.core.security import require_admin
from app.main import app as fastapi_app
from app.models.application import Application
from app.models.application_sequence import ApplicationSequence
from app.models.batch_import import BatchImport
from app.models.college_review import CollegeRanking, CollegeRankingItem
from app.models.enums import ApplicationStatus, Semester, SubTypeSelectionMode
from app.models.payment_roster import PaymentRosterItem, RosterStatus
from app.models.scholarship import ScholarshipConfiguration, ScholarshipRule, ScholarshipType
from app.models.system_setting import ConfigCategory, SystemSetting
from app.models.user import AdminScholarship, User, UserRole, UserType
from app.services.batch_import_service import SIS_LOOKUP_CONCURRENCY, BatchImportService
from app.services.manual_distribution_service import ManualDistributionService
from app.services.renewal_import_service import RenewalImportService
from app.services.roster_regeneration_service import RosterRegenerationService
from app.services.roster_service import RosterService
from app.services.supplementary_import_service import SupplementaryImportService

SMALL, LARGE = 2, 9
YEAR = 115


@contextmanager
def count_selects(engine):
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):  # noqa: ARG001
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


def _student(tag: str, n: int) -> User:
    number = f"{tag}{n:03d}"
    return User(nycu_id=number, name=number, email=f"{number}@x.tw", role=UserRole.student, user_type=UserType.student)


def _admin(tag: str) -> User:
    return User(nycu_id=f"{tag}adm", name=tag, email=f"{tag}@x.tw", role=UserRole.admin, user_type=UserType.employee)


def _scholarship(tag: str) -> ScholarshipType:
    return ScholarshipType(code=f"sch_{tag}", name=tag, description="x", sub_type_list=["nstc", "moe_1w"])


def _configuration(tag: str, scholarship_type_id: int) -> ScholarshipConfiguration:
    return ScholarshipConfiguration(
        scholarship_type_id=scholarship_type_id,
        academic_year=YEAR,
        semester=None,
        config_name=f"cfg {tag}",
        config_code=f"cfg_{tag}",
        amount=30000,
        is_active=True,
        has_college_quota=True,
        quotas={"nstc": {"E": 100}},
    )


def _ranked_application(tag: str, n: int, student: User, config: ScholarshipConfiguration) -> Application:
    return Application(
        app_id=f"APP-{tag}-{n}",
        user_id=student.id,
        scholarship_type_id=config.scholarship_type_id,
        scholarship_configuration_id=config.id,
        scholarship_subtype_list=["nstc"],
        sub_type_selection_mode=SubTypeSelectionMode.single,
        sub_scholarship_type="nstc",
        academic_year=YEAR,
        semester=None,
        status=ApplicationStatus.approved,
        amount=30000,
        agree_terms=True,
        student_data={"std_stdcode": student.nycu_id, "std_pid": f"A{n}", "std_cname": "生", "std_academyno": "E"},
        submitted_form_data={"fields": {}},
    )


def _ranking(scholarship_type_id: int) -> CollegeRanking:
    return CollegeRanking(
        scholarship_type_id=scholarship_type_id,
        sub_type_code="nstc",
        academic_year=YEAR,
        semester=None,
        is_finalized=True,
        ranking_status="finalized",
        distribution_executed=True,
    )


def _ranking_item(n: int, ranking: CollegeRanking, application: Application, config_id: int) -> CollegeRankingItem:
    return CollegeRankingItem(
        ranking_id=ranking.id,
        application_id=application.id,
        rank_position=n + 1,
        is_allocated=True,
        allocated_sub_type="nstc",
        allocation_config_id=config_id,
        status="allocated",
    )


# --- GET /users?include_permissions=true ---------------------------------------------


@pytest.mark.asyncio
async def test_user_list_loads_permissions_in_one_query(client, db):
    scholarships = [_scholarship("perm_a"), _scholarship("perm_b")]
    admins = [_admin(f"perm{n}") for n in range(LARGE)]
    db.add_all([*scholarships, *admins])
    await db.flush()
    # Every admin but the last holds both scholarships.
    db.add_all(AdminScholarship(admin_id=a.id, scholarship_id=s.id) for a in admins[:-1] for s in scholarships)
    await db.commit()

    fastapi_app.dependency_overrides[require_admin] = lambda: admins[0]
    try:
        with count_selects(db.get_bind()) as small:
            await client.get(f"/api/v1/users?size={SMALL}&include_permissions=true")
        with count_selects(db.get_bind()) as large:
            response = await client.get("/api/v1/users?size=100&include_permissions=true")
    finally:
        fastapi_app.dependency_overrides.pop(require_admin, None)

    assert response.status_code == 200, response.text
    assert len(large) == len(small)
    by_id = {u["id"]: u for u in response.json()["data"]["items"]}
    assert [s["code"] for s in by_id[admins[0].id]["scholarships"]] == ["sch_perm_a", "sch_perm_b"]
    assert by_id[admins[0].id]["scholarship_count"] == 2
    assert by_id[admins[-1].id]["scholarships"] == []
    assert by_id[admins[-1].id]["scholarship_count"] == 0


# --- admin rule and configuration lists ----------------------------------------------


async def _seed_rules(db, size: int) -> tuple[list[int], User]:
    """One scholarship holding SMALL rules and one holding `size`, all templates."""
    scholarships = [_scholarship("rule_s"), _scholarship("rule_l")]
    admin = _admin("rule")
    admin.role = UserRole.super_admin
    db.add_all([*scholarships, admin])
    await db.flush()
    db.add_all(
        ScholarshipRule(
            scholarship_type_id=scholarship.id,
            academic_year=YEAR,
            is_template=True,
            template_name=f"t{n}",
            rule_name=f"r{n}",
            rule_type="gpa",
            condition_field="gpa",
            operator=">=",
            expected_value="3",
            created_by=admin.id,
            updated_by=admin.id,
        )
        for scholarship, count in zip(scholarships, (SMALL, size))
        for n in range(count)
    )
    await db.commit()
    ids = [scholarship.id for scholarship in scholarships]
    db.expunge_all()
    return ids, admin


@pytest.mark.asyncio
async def test_rule_list_select_count_is_constant(client, db):
    (small_id, large_id), admin = await _seed_rules(db, LARGE)
    fastapi_app.dependency_overrides[require_admin] = lambda: admin
    try:
        with count_selects(db.get_bind()) as small:
            await client.get(f"/api/v1/admin/scholarship-rules?scholarship_type_id={small_id}")
        db.expunge_all()
        with count_selects(db.get_bind()) as large:
            response = await client.get(f"/api/v1/admin/scholarship-rules?scholarship_type_id={large_id}")
    finally:
        fastapi_app.dependency_overrides.pop(require_admin, None)

    assert response.status_code == 200, response.text
    assert len(response.json()["data"]) == LARGE
    assert len(large) == len(small)


@pytest.mark.asyncio
async def test_rule_template_list_select_count_is_constant(db):
    # Called directly: GET /scholarship-rules/{id} is declared first and shadows this route.
    (small_id, large_id), admin = await _seed_rules(db, LARGE)
    with count_selects(db.get_bind()) as small:
        await get_rule_templates(scholarship_type_id=small_id, current_user=admin, db=db)
    db.expunge_all()
    with count_selects(db.get_bind()) as large:
        result = await get_rule_templates(scholarship_type_id=large_id, current_user=admin, db=db)

    assert [t.template_name for t in result["data"]] == [f"t{n}" for n in range(LARGE)]
    assert len(large) == len(small)


@pytest.mark.asyncio
async def test_configuration_list_loads_modifiers_in_one_query(client, db):
    admins = [_admin(f"cfg{n}") for n in range(LARGE)]
    admins[0].role = UserRole.super_admin
    db.add_all(admins)
    await db.flush()
    sizes = {ConfigCategory.email: SMALL, ConfigCategory.features: LARGE}
    db.add_all(
        SystemSetting(key=f"{category.value}_{n}", value="v", category=category, last_modified_by=admins[n].id)
        for category, size in sizes.items()
        for n in range(size)
    )
    db.add(SystemSetting(key="untouched", value="v", category=ConfigCategory.features))
    await db.commit()

    fastapi_app.dependency_overrides[require_super_admin] = lambda: admins[0]
    try:
        with count_selects(db.get_bind()) as small:
            await client.get("/api/v1/admin/configurations?category=email")
        with count_selects(db.get_bind()) as large:
            response = await client.get("/api/v1/admin/configurations?category=features")
    finally:
        fastapi_app.dependency_overrides.pop(require_super_admin, None)

    assert response.status_code == 200, response.text
    (category,) = response.json()["data"]
    names = {item["key"]: item["modified_by_username"] for item in category["configurations"]}
    assert names == {"untouched": None, **{f"features_{n}": f"cfg{n}adm" for n in range(LARGE)}}
    assert len(large) == len(small)


# --- saving the distribution grid ----------------------------------------------------


async def _allocate_selects(db, tag: str, size: int) -> int:
    scholarship, admin = _scholarship(tag), _admin(tag)
    db.add_all([scholarship, admin])
    await db.flush()
    config = _configuration(tag, scholarship.id)
    ranking = _ranking(scholarship.id)
    students = [_student(tag, n) for n in range(size)]
    db.add_all([config, ranking, *students])
    await db.flush()
    applications = [_ranked_application(tag, n, s, config) for n, s in enumerate(students)]
    db.add_all(applications)
    await db.flush()
    items = [_ranking_item(n, ranking, a, config.id) for n, a in enumerate(applications)]
    db.add_all(items)
    await db.commit()
    item_ids = [item.id for item in items]
    scholarship_id, admin_id = scholarship.id, admin.id
    db.expunge_all()

    with count_selects(db.get_bind()) as selects:
        result = await ManualDistributionService(db).allocate(
            scholarship_id,
            YEAR,
            "yearly",
            [{"ranking_item_id": i, "sub_type_code": "nstc", "allocation_config_id": None} for i in item_ids],
            admin_user_id=admin_id,
        )
    assert result["updated_count"] == size
    return len(selects)


@pytest.mark.asyncio
async def test_allocate_select_count_is_constant(db):
    assert await _allocate_selects(db, "als", SMALL) == await _allocate_selects(db, "all", LARGE)


# --- roster generation and reconcile -------------------------------------------------


def _seed_distribution(db_sync, tag: str, size: int) -> tuple[int, int]:
    scholarship, admin = _scholarship(tag), _admin(tag)
    db_sync.add_all([scholarship, admin])
    db_sync.flush()
    config = _configuration(tag, scholarship.id)
    ranking = _ranking(scholarship.id)
    students = [_student(tag, n) for n in range(size)]
    db_sync.add_all([config, ranking, *students])
    db_sync.flush()
    applications = [_ranked_application(tag, n, s, config) for n, s in enumerate(students)]
    db_sync.add_all(applications)
    db_sync.flush()
    db_sync.add_all(_ranking_item(n, ranking, a, config.id) for n, a in enumerate(applications))
    db_sync.commit()
    ids = scholarship.id, admin.id
    db_sync.expunge_all()
    return ids


@pytest.fixture
def no_excel(monkeypatch):
    monkeypatch.setattr("app.services.excel_export_service.ExcelExportService.export_roster_to_excel", Mock())


def _generate(db_sync, scholarship_id: int, admin_id: int):
    (roster,) = (
        RosterService(db_sync)
        .generate_rosters_from_distribution(
            scholarship_id, YEAR, "yearly", admin_id, student_verification_enabled=False
        )
        .created
    )
    return roster


def test_roster_generation_select_count_is_constant(db_sync, no_excel):
    counts = []
    for tag, size in (("rgs", SMALL), ("rgl", LARGE)):
        ids = _seed_distribution(db_sync, tag, size)
        with count_selects(db_sync.get_bind()) as selects:
            roster = _generate(db_sync, *ids)
        assert roster.qualified_count == size
        assert {item.allocated_sub_type for item in roster.items} == {"nstc"}
        counts.append(len(selects))
    assert counts[0] == counts[1]


def test_roster_regeneration_select_count_is_constant(db_sync, no_excel):
    counts = []
    for tag, size in (("rrs", SMALL), ("rrl", LARGE)):
        scholarship_id, admin_id = _seed_distribution(db_sync, tag, size)
        roster_id = _generate(db_sync, scholarship_id, admin_id).id
        db_sync.expunge_all()
        with count_selects(db_sync.get_bind()) as selects:
            result = RosterRegenerationService(db_sync).regenerate_roster(
                roster_id=roster_id, admin_user_id=admin_id, student_verification_enabled=False
            )
        assert result.rebuilt_items == size
        counts.append(len(selects))
    assert counts[0] == counts[1]


def test_reconcile_removal_select_count_is_constant(db_sync, no_excel):
    counts = []
    for tag, size in (("rcs", SMALL), ("rcl", LARGE)):
        scholarship_id, admin_id = _seed_distribution(db_sync, tag, size)
        roster = _generate(db_sync, scholarship_id, admin_id)
        assert roster.status == RosterStatus.COMPLETED
        roster_id = roster.id
        # Un-allocate everyone, so every roster item becomes removable.
        ranking_ids = select(CollegeRanking.id).where(CollegeRanking.scholarship_type_id == scholarship_id)
        db_sync.query(CollegeRankingItem).filter(CollegeRankingItem.ranking_id.in_(ranking_ids)).update(
            {"is_allocated": False}, synchronize_session=False
        )
        db_sync.commit()
        item_ids = [i for (i,) in db_sync.query(PaymentRosterItem.id).filter_by(roster_id=roster_id)]
        db_sync.expunge_all()

        with count_selects(db_sync.get_bind()) as selects:
            result = RosterService(db_sync).reconcile_roster(roster_id, [], item_ids, admin_id)
        assert len(result["removed"]) == size
        assert result["qualified_count"] == 0
        counts.append(len(selects))
    assert counts[0] == counts[1]


# --- imports -------------------------------------------------------------------------


def _import_rows(tag: str, size: int) -> list[dict]:
    return [
        {
            "row_number": n + 2,
            "student_id": f"{tag}{n:03d}",
            "student_name": "生",
            "sub_type": "nstc",
            "sub_types": ["nstc"],
            "postal_account": f"00{n}",
            "advisor_nycu_id": f"{tag}P{n}".upper(),
            "custom_fields": {},
        }
        for n in range(size)
    ]


def _sis(snapshot=None) -> Mock:
    async def lookup(student_id, **_):
        return {"std_stdcode": student_id, "std_cname": "生"}

    return Mock(api_enabled=True, get_student_basic_info=lookup, get_student_snapshot=snapshot or lookup)


async def _seed_import(db, tag: str, size: int, import_type: str) -> tuple[BatchImport, ScholarshipConfiguration]:
    scholarship, importer = _scholarship(tag), _admin(tag)
    # One distinct advisor per student: the worst case for a per-row lookup.
    professors = [
        User(nycu_id=f"{tag}p{n}", name="師", role=UserRole.professor, user_type=UserType.employee) for n in range(size)
    ]
    db.add_all([scholarship, importer, *professors])
    await db.flush()
    config = _configuration(tag, scholarship.id)
    batch = BatchImport(
        importer_id=importer.id,
        college_code="E",
        scholarship_type_id=scholarship.id,
        academic_year=YEAR,
        file_name="x.xlsx",
        total_records=size,
        import_type=import_type,
    )
    db.add_all([config, batch])
    await db.commit()
    return batch, config


@pytest.mark.asyncio
async def test_batch_import_select_count_is_constant(db):
    counts = []
    for tag, size in (("bis", SMALL), ("bil", LARGE)):
        batch, config = await _seed_import(db, tag, size, "new")
        with count_selects(db.get_bind()) as selects:
            ids, errors = await BatchImportService(db, _sis()).create_applications_from_batch(
                batch, _import_rows(tag, size), config.scholarship_type_id, YEAR, None
            )
        counts.append(len(selects))
        assert errors == []
        rows = (await db.execute(select(Application).where(Application.id.in_(ids)))).scalars().all()
        # Lowercase accounts still match the uppercased 人事代號, each student their own.
        assert len({a.professor_id for a in rows} - {None}) == size
    assert counts[0] == counts[1]


@pytest.mark.asyncio
async def test_supplementary_import_select_count_is_constant(db):
    counts = []
    for tag, size in (("sis", SMALL), ("sil", LARGE)):
        _, config = await _seed_import(db, tag, size, "new")
        await db.refresh(config, ["scholarship_type"])
        rows = _import_rows(tag, size)
        service = SupplementaryImportService(db)
        with count_selects(db.get_bind()) as selects:
            users = await service.find_or_create_users({r["student_id"]: {"std_cname": "生"} for r in rows})
            profiles = await service.upsert_user_profiles(users, rows)
            created, unresolved = await service.create_applications(rows, users, {}, config, 1, profiles)
        counts.append(len(selects))
        assert (created, unresolved) == (size, [])
    assert counts[0] == counts[1]


@pytest.mark.asyncio
async def test_renewal_import_select_count_is_constant_and_ids_stay_sequential(db):
    counts = []
    for tag, size in (("ris", SMALL), ("ril", LARGE)):
        batch, config = await _seed_import(db, tag, size, "renewal")
        with count_selects(db.get_bind()) as selects:
            ids, _ = await RenewalImportService(db, _sis()).create_renewals_from_batch(
                batch, _import_rows(tag, size), config.scholarship_type_id, YEAR, None
            )
        counts.append(len(selects))
        assert len(ids) == size
    assert counts[0] == counts[1]
    app_ids = (await db.execute(select(Application.app_id).order_by(Application.id))).scalars().all()
    assert app_ids == [f"APP-{YEAR}-0-{n:05d}R" for n in range(1, SMALL + LARGE + 1)]


@pytest.mark.asyncio
async def test_renewal_import_finishes_sis_lookups_before_locking_the_sequence(db):
    """The sequence lock blocks online submissions, so no SIS call may run under it."""
    batch, config = await _seed_import(db, "lock", LARGE, "renewal")
    events: list[str] = []

    async def snapshot(student_id, **_):
        events.append("sis")
        return {"std_stdcode": student_id}

    def record(conn, cursor, statement, parameters, context, executemany):  # noqa: ARG001
        if ApplicationSequence.__tablename__ in statement:
            events.append("sequence")

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        await RenewalImportService(db, _sis(snapshot)).create_renewals_from_batch(
            batch, _import_rows("lock", LARGE), config.scholarship_type_id, YEAR, None
        )
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert events[:LARGE] == ["sis"] * LARGE
    assert set(events[LARGE:]) == {"sequence"}


@pytest.mark.asyncio
async def test_renewal_import_reports_first_failing_row_and_stops_asking_sis(db):
    size = SIS_LOOKUP_CONCURRENCY * 3
    batch, config = await _seed_import(db, "fail", size, "renewal")
    rows = _import_rows("fail", size)
    missing = {rows[4]["student_id"], rows[7]["student_id"]}

    async def snapshot(student_id, **_):
        if student_id in missing:
            raise NotFoundError("student", student_id)
        return {"std_stdcode": student_id}

    lookup = AsyncMock(side_effect=snapshot)
    with pytest.raises(BatchImportError, match=rows[4]["student_id"]):
        await RenewalImportService(db, _sis(lookup)).create_renewals_from_batch(
            batch, rows, config.scholarship_type_id, YEAR, None
        )

    assert batch.error_summary["failed_at_row"] == rows[4]["row_number"]
    assert lookup.await_count == SIS_LOOKUP_CONCURRENCY


@pytest.mark.asyncio
async def test_renewal_preview_stops_after_the_wave_that_found_sis_down(db):
    size = SIS_LOOKUP_CONCURRENCY * 3
    batch, config = await _seed_import(db, "down", size, "renewal")
    sis = _sis()
    sis.get_student_basic_info = AsyncMock(side_effect=ServiceUnavailableError("SIS down"))

    errors, warnings = await RenewalImportService(db, sis).validate_and_preview(
        _import_rows("down", size), "E", config.scholarship_type_id, YEAR, Semester.yearly.value
    )

    assert errors == []
    assert [w["row_number"] for w in warnings if w["warning_type"] == "student_api_unavailable"] == [2]
    assert sis.get_student_basic_info.await_count == SIS_LOOKUP_CONCURRENCY
