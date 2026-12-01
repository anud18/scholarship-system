"""The admin application list must carry quota_allocation_status to the
frontend, which labels distributed rows 已審核 / 未獲分發 (#1549).

ApplicationListResponse silently drops unknown keys, so a field added only
to the endpoint's dict never reaches the client.
"""

from app.schemas.application import ApplicationListResponse


def test_list_response_keeps_quota_allocation_status():
    row = ApplicationListResponse.model_validate(
        {
            "id": 1,
            "app_id": "APP-114-0-00001",
            "user_id": 1,
            "scholarship_type_id": 1,
            "status": "approved",
            "status_name": "已核准",
            "quota_allocation_status": "rejected",
            "academic_year": 114,
            "student_data": {},
            "submitted_form_data": {},
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z",
        }
    )
    assert row.model_dump()["quota_allocation_status"] == "rejected"
