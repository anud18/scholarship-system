"""Property regressions for staff spreadsheet imports.

- PR #1146 (#1140): batch import read whole columns as int64, so text cells
  lost their leading zeros (聯絡電話 "09…", 郵局帳號 "000…").
- PR #871: the whitelist parser turned an empty 學號 / 子獎學金類型 cell into
  the literal string "None" and imported it.
- Also pinned (not tied to one PR): sub-type marks become the applied set
  with moe_1w first; the order never comes from cell numbers.

Every case writes a real .xlsx with openpyxl and parses the bytes.
"""

import asyncio
import io
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from openpyxl import Workbook

from app.services.batch_import_service import BatchImportService
from app.services.whitelist_excel_service import WhitelistExcelService

pytestmark = [pytest.mark.unit, pytest.mark.slow]

DIGIT_TEXT = st.from_regex(r"\A0[0-9]{5,13}\Z")
STUDENT_IDS = st.from_regex(r"\A[0-9]{7,9}\Z")
SUB_TYPES = ["nstc", "moe_1w", "moe_2w"]


def _xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    for row in ws.iter_rows():
        for cell in row:
            if isinstance(cell.value, str):
                cell.number_format = "@"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class _Db:
    def __init__(self, scholarship):
        self.scholarship = scholarship

    async def get(self, _model, _id):
        return self.scholarship


def _batch_parse(content):
    scholarship = SimpleNamespace(code="phd", sub_type_list=["NSTC", "moe_1w", "moe_2w", "general"])
    service = BatchImportService(_Db(scholarship))

    async def field_definitions(_code):
        return {"contact_phone": SimpleNamespace(field_label="聯絡電話", field_name="contact_phone", field_type="text")}

    service.fetch_field_definitions = field_definitions
    return asyncio.run(service.parse_excel_file(content, 1, 114, "first"))


@st.composite
def batch_rows(draw):
    ids = draw(st.lists(STUDENT_IDS, min_size=1, max_size=5, unique=True))
    rows = []
    for sid in ids:
        marks = {code: draw(st.sampled_from([None, 0, 1, 2, "V", "✓"])) for code in SUB_TYPES}
        rows.append(
            {
                "學號": sid,
                "學生姓名": draw(st.sampled_from(["王小明", "李 四", "Chen"])),
                "郵局帳號": draw(DIGIT_TEXT),
                "聯絡電話": draw(DIGIT_TEXT),
                "國科會": marks["nstc"],
                "moe_1w": marks["moe_1w"],
                "moe_2w": marks["moe_2w"],
            }
        )
    return rows


def _marked(cell):
    return cell not in (None, 0)


@settings(max_examples=60, deadline=None)
@given(rows=batch_rows())
def test_batch_import_keeps_text_cells_and_sub_type_marks_exactly(rows):
    header = list(rows[0])
    parsed, errors = _batch_parse(_xlsx([header] + [[r[h] for h in header] for r in rows]))

    def expected_sub_types(row):
        labels = (("nstc", "國科會"), ("moe_1w", "moe_1w"), ("moe_2w", "moe_2w"))
        return [code for code, label in labels if _marked(row[label])]

    marked = [r for r in rows if expected_sub_types(r)]
    assert {e.student_id for e in errors} == {r["學號"] for r in rows if not expected_sub_types(r)}
    assert all(e.error_type == "missing_sub_type" for e in errors)
    assert [p["student_id"] for p in parsed] == [r["學號"] for r in marked]
    for row, out in zip(marked, parsed):
        assert out["postal_account"] == row["郵局帳號"]
        assert out["custom_fields"]["contact_phone"] == row["聯絡電話"]
        expected = expected_sub_types(row)
        assert sorted(out["sub_types"]) == sorted(expected)
        if "moe_1w" in expected:
            assert out["sub_types"][0] == "moe_1w"


WHITELIST_CELL = st.one_of(
    st.none(), st.just(""), st.just("  "), STUDENT_IDS, st.sampled_from(SUB_TYPES + ["NSTC", "x"])
)


@settings(max_examples=150, deadline=None)
@given(
    rows=st.lists(
        st.tuples(WHITELIST_CELL, st.one_of(st.none(), st.just("王小明")), WHITELIST_CELL, st.none()),
        max_size=8,
    )
)
def test_whitelist_rows_partition_into_imported_or_reported_and_never_import_none(rows):
    content = _xlsx([["學號", "姓名", "子獎學金類型", "備註"]] + [list(r) for r in rows])
    ok, errors = WhitelistExcelService().parse_import_excel(content, SUB_TYPES)

    non_blank = [r for r in rows if any(c is not None and str(c).strip() for c in r)]
    assert len(ok) + len(errors) == len(non_blank)
    for entry in ok:
        assert entry["nycu_id"] and entry["nycu_id"] != "None"
        assert entry["sub_type"] in SUB_TYPES
    assert len({(e["nycu_id"], e["sub_type"]) for e in ok}) == len(ok)
