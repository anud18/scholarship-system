"""
Source-invariant test: after the shared-pool migration `CollegeRankingItem`
no longer has an `allocation_year` column, so the payment-roster
`allocation_map` builder must read `allocation_config_id`. A stale
`ri.allocation_year` read would raise AttributeError at request time
(the roster preview builds this map for every allocated item).
"""

from pathlib import Path

PREVIEW = Path(__file__).resolve().parents[2] / "app" / "services" / "roster_preview_service.py"


def test_allocation_map_reads_allocation_config_id_not_year():
    source = PREVIEW.read_text(encoding="utf-8")
    # The dropped column must not be read off a CollegeRankingItem row alias.
    assert "ri.allocation_year" not in source
    # The map must now carry the consumed-config id.
    assert "ri.allocation_config_id" in source
    assert '"allocation_config_id": ri.allocation_config_id' in source


def test_student_info_exposes_allocation_config_id():
    source = PREVIEW.read_text(encoding="utf-8")
    # student_info carries the consumed-config id so the UI can attribute each
    # allocated slot to the config whose quota it drew from.
    assert "allocation = allocation_map.get(application.id, {})" in source
    assert '"allocation_config_id": allocation.get("allocation_config_id")' in source
    # The borrowed display year is exposed too: StudentRosterPreview renders
    # "{allocation_year}年" so admins see which year's quota a shared-pool slot
    # consumed. It MUST be derived from the consumed config's academic_year
    # (`consumed_year_by_id`), never read off the dropped
    # CollegeRankingItem.allocation_year column — that dropped-column read is
    # separately forbidden by test_allocation_map_reads_allocation_config_id_not_year.
    assert "consumed_year_by_id" in source
    assert '"allocation_year": allocation.get("allocation_year")' in source


def test_endpoint_does_not_read_dropped_allocation_year():
    # The map moved to roster_preview_service; keep the dropped-column guard on the endpoint too.
    endpoint = Path(__file__).resolve().parents[2] / "app" / "api" / "v1" / "endpoints" / "payment_rosters.py"
    assert "ri.allocation_year" not in endpoint.read_text(encoding="utf-8")
