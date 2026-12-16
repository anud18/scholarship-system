"""Property regressions for which form field holds an application's 郵局帳號.

- PR #1444/#1445 (#1443) + follow-up 76addac8: a wizard application can carry
  another student's account in `postal_account` (leaked via the shared
  form-config prefill) next to the student's own `account_number`. Roster
  generation, bank verification and the manual-correction writer each used a
  different field order, so the roster paid the leaked account and an admin
  correction landed in a field the roster never read.
- #1571: on legacy FLAT form data (`account_number` outside `fields`) the
  correction writer still created `fields.postal_account`, which the reader
  ranks below the flat `account_number`, so the correction was ignored.
"""

import asyncio
import copy

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.models.application import Application
from app.services.bank_verification_service import BankVerificationService
from app.utils.bank_account_fields import (
    BANK_ACCOUNT_FIELD_KEYS,
    normalize_account_number,
    submitted_bank_account,
    validate_postal_account_format,
)

pytestmark = [pytest.mark.unit, pytest.mark.slow]

ACCOUNTS = st.from_regex(r"\A[0-9]{14}\Z")
MAYBE_EMPTY = st.one_of(st.just(""), st.none(), ACCOUNTS)
LEGACY_LABELS = ["帳戶號碼", "帳號", "郵局帳號"]


@st.composite
def wizard_form_data(draw):
    """`fields` entries for any subset of the account keys, values possibly blank."""
    keys = draw(st.lists(st.sampled_from(list(BANK_ACCOUNT_FIELD_KEYS) + LEGACY_LABELS), unique=True, max_size=5))
    draw(st.randoms()).shuffle(keys)
    fields = {k: {"field_id": k, "value": draw(MAYBE_EMPTY)} for k in keys}
    fields["student_name"] = {"value": draw(st.text(max_size=5))}
    return {"fields": fields}


@settings(max_examples=300, deadline=None)
@given(own=ACCOUNTS, leaked=ACCOUNTS, form=wizard_form_data())
def test_the_students_own_account_number_always_wins_over_a_leaked_postal_account(own, leaked, form):
    form["fields"]["account_number"] = {"value": own}
    form["fields"]["postal_account"] = {"value": leaked}
    assert submitted_bank_account(form) == own


@settings(max_examples=300, deadline=None)
@given(form=wizard_form_data())
def test_reader_returns_the_first_nonblank_account_in_priority_order(form):
    fields = form["fields"]
    lookup = list(BANK_ACCOUNT_FIELD_KEYS) + LEGACY_LABELS
    expected = next((fields[k]["value"] for k in lookup if k in fields and fields[k]["value"]), "")
    assert submitted_bank_account(form) == expected


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def scalars(self):
        return self

    def all(self):
        return []


class _Db:
    """Async-session stand-in: first execute() loads the application, the rest find nothing."""

    def __init__(self, application):
        self.results = [application]

    async def execute(self, _stmt):
        return _Result(self.results.pop(0) if self.results else None)

    async def commit(self):
        return None

    async def refresh(self, _obj):
        return None

    def add(self, _obj):
        return None

    async def flush(self):
        return None


def _apply_admin_correction(form_data, corrected):
    application = Application(id=1, user_id=1, submitted_form_data=copy.deepcopy(form_data), meta_data={})
    service = BankVerificationService(_Db(application))
    asyncio.run(
        service.manual_review_bank_info(
            application_id=1,
            account_number_approved=None,
            account_number_corrected=corrected,
            account_holder_approved=None,
            account_holder_corrected=None,
            review_notes=None,
            reviewer_username="admin",
        )
    )
    return application.submitted_form_data


@settings(max_examples=150, deadline=None)
@given(form=wizard_form_data(), corrected=ACCOUNTS)
def test_an_admin_correction_is_what_the_roster_then_reads(form, corrected):
    updated = _apply_admin_correction(form, corrected)
    assert submitted_bank_account(updated) == corrected


@st.composite
def legacy_form_data(draw):
    """Wizard `fields` plus FLAT copies of any account keys, as older applications stored them."""
    form = draw(wizard_form_data())
    flat_keys = draw(st.lists(st.sampled_from(list(BANK_ACCOUNT_FIELD_KEYS) + LEGACY_LABELS), unique=True, max_size=5))
    form.update({k: draw(MAYBE_EMPTY) for k in flat_keys})
    return form


@settings(max_examples=200, deadline=None)
@given(form=legacy_form_data(), corrected=ACCOUNTS)
def test_an_admin_correction_wins_over_legacy_flat_account_fields(form, corrected):
    updated = _apply_admin_correction(form, corrected)
    assert submitted_bank_account(updated) == corrected


@settings(max_examples=200, deadline=None)
@given(digits=ACCOUNTS, separators=st.lists(st.sampled_from([" ", "-", "　", ""]), min_size=14, max_size=14))
def test_postal_account_validation_ignores_group_separators(digits, separators):
    typed = "".join(d + s for d, s in zip(digits, separators))
    assert normalize_account_number(typed) == digits
    assert validate_postal_account_format(typed) == (True, None)


@settings(max_examples=200, deadline=None)
@given(raw=st.text(max_size=30))
def test_postal_account_is_valid_exactly_when_it_has_fourteen_digits(raw):
    is_valid, message = validate_postal_account_format(raw)
    digits = normalize_account_number(raw)
    assert is_valid == (bool(raw) and len(digits) == 14 and digits.isascii())
    assert (message is None) == is_valid
