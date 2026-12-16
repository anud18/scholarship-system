"""Property regressions for the Portal `mail` claim (PR #1479).

The bug: NYCU Portal sends `mail: ""` for accounts without an address. The
empty string was stored, then failed EmailStr when the user was serialised,
which blocked both SSO login and the admin 權限管理 role form (422).
"""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import TypeAdapter

from app.schemas.user import UserCreate, UserUpdate
from app.utils.portal_email import normalize_portal_email

pytestmark = [pytest.mark.unit, pytest.mark.slow]

WHITESPACE = st.text(alphabet=" \t\n\r　", max_size=4)
VALID_EMAILS = st.sampled_from(["a@nycu.edu.tw", "student.001@g.nycu.edu.tw", "x_y@example.com"])
PORTAL_MAIL = st.one_of(
    st.none(),
    st.integers(),
    st.booleans(),
    st.lists(st.text(max_size=3), max_size=2),
    WHITESPACE,
    st.text(max_size=30),
    st.builds(lambda pad, email, pad2: pad + email + pad2, WHITESPACE, VALID_EMAILS, WHITESPACE),
)
EMAIL_ADAPTER = TypeAdapter(UserCreate.model_fields["email"].annotation)


@settings(max_examples=300, deadline=None)
@given(mail=PORTAL_MAIL)
def test_stored_portal_mail_is_none_or_a_valid_trimmed_address(mail):
    stored = normalize_portal_email(mail)
    assert stored is None or (stored == stored.strip() and stored)
    if stored is not None:
        EMAIL_ADAPTER.validate_python(stored)


@settings(max_examples=300, deadline=None)
@given(mail=PORTAL_MAIL)
def test_whatever_sso_stores_round_trips_through_the_admin_user_forms(mail):
    """The role form echoes the stored address back — blank when there is none."""
    echoed = normalize_portal_email(mail) or ""

    UserCreate(nycu_id="u1", email=echoed)
    update = UserUpdate(email=echoed, role="college")
    if not echoed:
        assert "email" not in update.model_dump(exclude_unset=True), "a blank echo must not wipe the address"


@settings(max_examples=100, deadline=None)
@given(email=VALID_EMAILS, pad=WHITESPACE, pad2=WHITESPACE)
def test_padding_never_loses_a_real_address(email, pad, pad2):
    assert normalize_portal_email(pad + email + pad2) == email
