"""Property regressions for get_roster_period_dates (fixed in PR #836, issue #834).

The bug: the "semester is None → yearly" catch-all was checked before the
roster_cycle branches, so a monthly / semi-yearly roster of a yearly
scholarship got the whole Sep–Aug academic year as its period, and a
first/second-semester roster on a yearly cycle got the yearly window too.
"""

import calendar
from datetime import timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.utils.academic_period import get_roster_period_dates

pytestmark = [pytest.mark.unit, pytest.mark.slow]

ROC_YEARS = st.integers(min_value=100, max_value=150)
MONTHS = st.integers(min_value=1, max_value=12)
YEARLY_SEMESTERS = st.sampled_from([None, "annual"])
ANY_SEMESTER = st.sampled_from([None, "annual", "first", "second"])


@settings(max_examples=150, deadline=None)
@given(year=ROC_YEARS, month=MONTHS, semester=ANY_SEMESTER)
def test_monthly_roster_period_is_exactly_one_calendar_month(year, month, semester):
    dates = get_roster_period_dates(year, semester, "monthly", f"{year}-{month:02d}")
    start, end = dates["start_date"], dates["end_date"]

    assert start.month == month and start.day == 1
    assert (end.year, end.month) == (start.year, start.month)
    assert end.day == calendar.monthrange(start.year, month)[1]


@settings(max_examples=150, deadline=None)
@given(year=ROC_YEARS, month=MONTHS, semester=YEARLY_SEMESTERS)
def test_yearly_monthly_roster_month_falls_inside_its_academic_year(year, month, semester):
    """Sep–Dec belong to the first western year of the academic year, Jan–Aug to the next.

    Supporting invariant, unverified: it also passes on the pre-fix code.
    """
    dates = get_roster_period_dates(year, semester, "monthly", f"{year}-{month:02d}")
    academic = get_roster_period_dates(year, None, "yearly", str(year))

    assert academic["start_date"] <= dates["start_date"]
    assert dates["end_date"] <= academic["end_date"]


@settings(max_examples=100, deadline=None)
@given(year=ROC_YEARS, half=st.sampled_from(["H1", "H2", "h1", "h2"]), semester=ANY_SEMESTER)
def test_semi_yearly_halves_partition_the_academic_year(year, half, semester):
    h1 = get_roster_period_dates(year, semester, "semi_yearly", f"{year}-H1")
    h2 = get_roster_period_dates(year, semester, "semi_yearly", f"{year}-H2")
    academic = get_roster_period_dates(year, None, "yearly", str(year))
    picked = get_roster_period_dates(year, semester, "semi_yearly", f"{year}-{half}")

    assert h1["start_date"] == academic["start_date"]
    assert h2["end_date"] == academic["end_date"]
    assert h1["end_date"] + timedelta(days=1) == h2["start_date"]
    assert picked == (h1 if half.upper() == "H1" else h2)


@settings(max_examples=100, deadline=None)
@given(year=ROC_YEARS, semester=st.sampled_from(["first", "second"]), cycle=st.sampled_from(["yearly", "per_semester"]))
def test_semester_roster_period_is_never_the_whole_academic_year(year, semester, cycle):
    dates = get_roster_period_dates(year, semester, cycle, f"{year}-{1 if semester == 'first' else 2}")
    academic = get_roster_period_dates(year, None, "yearly", str(year))
    western = year + 1911

    assert dates != academic
    expected_start_month = 8 if semester == "first" else 2
    expected_start_year = western if semester == "first" else western + 1
    assert (dates["start_date"].year, dates["start_date"].month) == (expected_start_year, expected_start_month)
    assert (dates["end_date"] - dates["start_date"]).days < 200
