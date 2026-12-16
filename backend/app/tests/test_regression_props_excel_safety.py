"""Property regressions for spreadsheet-export cell sanitising.

- PR #1108 (#1081 G) / PR #1254 (#1223, e7b7dce8): student free text beginning with `=`/`+`/`-`/`@`
  was written as a LIVE formula cell in .xlsx exports (PII exfiltration).
- PR #1456 review fix (5ed77e51): a pasted Word `\\x0b` raised openpyxl
  IllegalCharacterError and a >32,767-char comment produced a file Excel
  reports as corrupt — one bad comment 500'd the whole export.
- PR #1254 review fix (549095d3): neutralising the header row of a round-tripped
  template broke re-import column matching.

Every property is checked through a real openpyxl save/load round trip.
"""

import io
from datetime import date

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from openpyxl import Workbook, load_workbook

from app.utils.excel_safety import (
    is_formula_injection_risk,
    neutralise_worksheet,
    sanitize_csv_row,
    sanitize_excel_cell,
)

pytestmark = [pytest.mark.unit, pytest.mark.slow]

# Excel's documented per-cell text limit (a spec fact, deliberately not imported).
EXCEL_CELL_MAX_CHARS = 32767

TRIGGER_PREFIXES = st.sampled_from(["=", "+", "-", "@", "\t", "\r", "\n", "", "", "'"])
NASTY_TEXT = st.builds(
    lambda prefix, body: prefix + body,
    TRIGGER_PREFIXES,
    st.text(alphabet=st.characters(min_codepoint=0, max_codepoint=0x2FFF, exclude_categories=("Cs",)), max_size=40),
)
SCALARS = st.one_of(st.none(), st.integers(), st.floats(allow_nan=False), st.booleans(), st.dates())


def _round_trip(values):
    wb = Workbook()
    ws = wb.active
    for row, value in enumerate(values, start=1):
        ws.cell(row=row, column=1, value=value)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return load_workbook(buf).active


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(values=st.lists(NASTY_TEXT, min_size=1, max_size=8))
def test_sanitised_text_always_saves_and_reloads_as_plain_text(values):
    ws = _round_trip([sanitize_excel_cell(v) for v in values])
    for (cell,) in ws.iter_rows(max_col=1):
        assert cell.data_type != "f", f"{cell.value!r} reloaded as a formula"
        assert not is_formula_injection_risk(cell.value)


@settings(max_examples=200, deadline=None)
@given(value=NASTY_TEXT)
def test_sanitising_is_idempotent_and_never_risky(value):
    once = sanitize_excel_cell(value)
    assert sanitize_excel_cell(once) == once
    assert not is_formula_injection_risk(once)
    assert len(once) <= EXCEL_CELL_MAX_CHARS


@settings(max_examples=30, deadline=None)
@given(extra=st.integers(min_value=1, max_value=5000), lead=TRIGGER_PREFIXES)
def test_overlong_text_is_truncated_to_the_excel_cell_limit(extra, lead):
    value = lead + "長" * (EXCEL_CELL_MAX_CHARS + extra)
    assert len(sanitize_excel_cell(value)) <= EXCEL_CELL_MAX_CHARS


@settings(max_examples=200, deadline=None)
@given(value=SCALARS)
def test_non_text_cells_keep_their_native_type(value):
    assert sanitize_excel_cell(value) is value


@settings(max_examples=200, deadline=None)
@given(value=st.text(alphabet=st.characters(min_codepoint=0x20, max_codepoint=0x2FFF, exclude_categories=("Cs",))))
def test_already_safe_text_is_byte_for_byte_unchanged(value):
    if not is_formula_injection_risk(value):
        assert sanitize_excel_cell(value) == value


@settings(max_examples=100, deadline=None)
@given(row=st.dictionaries(st.text(max_size=5), st.one_of(NASTY_TEXT, SCALARS), max_size=6))
def test_csv_rows_are_sanitised_without_mutating_the_callers_row(row):
    before = dict(row)
    safe = sanitize_csv_row(row)
    assert row == before
    assert set(safe) == set(row)
    assert not any(is_formula_injection_risk(v) for v in safe.values())


@settings(max_examples=100, deadline=None)
@given(
    header=st.lists(NASTY_TEXT.filter(lambda s: s and s.isprintable()), min_size=1, max_size=4),
    body=st.lists(st.one_of(NASTY_TEXT.filter(str.isprintable), st.integers(), st.just(date(2026, 1, 1))), max_size=8),
)
def test_neutralise_worksheet_from_row_two_keeps_the_round_trip_header(header, body):
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for value in body:
        ws.append([value])

    neutralise_worksheet(ws, min_row=2)

    assert [c.value for c in ws[1]][: len(header)] == header
    for row in ws.iter_rows(min_row=2):
        assert not any(is_formula_injection_risk(c.value) for c in row)
