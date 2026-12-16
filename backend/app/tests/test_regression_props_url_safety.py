"""Property regressions for admin-supplied links (PR #1470, stored XSS).

The bug: notification action links accepted `javascript:` / `data:` URLs, which
the notification panel navigates to on click. The property is stated against
how a BROWSER resolves the stored value (WHATWG URL parsing: surrounding C0
controls/spaces trimmed, tab/LF/CR removed anywhere, `\\` read as `/`), not
against the validator's own string checks, so obfuscations like
" JaVa\\tScRiPt:" or "/\\t/evil.example" are covered.
"""

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.models.notification import Notification
from app.schemas.footer_link import FooterLinkCreate
from app.schemas.notification import NotificationCreate, NotificationUpdate

pytestmark = [pytest.mark.unit, pytest.mark.slow]

SAFE_SCHEMES = {"http", "https"}
_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*):")

URL_PIECES = st.sampled_from(
    [
        "javascript",
        "JaVaScRiPt",
        "data",
        "vbscript",
        "http",
        "https",
        "HTTPS",
        ":",
        "/",
        "//",
        "\\",
        "\t",
        "\n",
        "\r",
        "\x00",
        "\x01",
        "\x7f",
        " ",
        "　",
        "evil.example",
        "applications",
        "alert(1)",
        "text/html,<script>",
        "?",
        "#",
        "@",
        "%0a",
        "%2f",
    ]
)
URL_LIKE = st.one_of(st.lists(URL_PIECES, max_size=8).map("".join), st.text(max_size=30))


def browser_resolution(url: str):
    """('same-origin', None) | ('absolute', scheme) | ('other-host', None) as a browser sees `url`."""
    s = url.strip("".join(chr(c) for c in range(0x21)))
    s = re.sub(r"[\t\n\r]", "", s)
    match = _SCHEME_RE.match(s)
    if match:
        return "absolute", match.group(1).lower()
    if s.replace("\\", "/").startswith("//"):
        return "other-host", None
    return "same-origin", None


def assert_browser_safe(stored, *, allow_relative: bool):
    if stored is None:
        return
    kind, scheme = browser_resolution(stored)
    if kind == "absolute":
        assert scheme in SAFE_SCHEMES, f"{stored!r} navigates to scheme {scheme!r}"
    else:
        assert allow_relative and kind == "same-origin", f"{stored!r} resolves {kind}"


def _accepted_action_url(schema, url):
    try:
        if schema is NotificationCreate:
            return schema(title="t", message="m", action_url=url).action_url
        return schema(action_url=url).action_url
    except ValidationError:
        return None


@settings(max_examples=300, deadline=None)
@given(url=URL_LIKE, schema=st.sampled_from([NotificationCreate, NotificationUpdate]))
def test_notification_action_url_never_navigates_off_http(url, schema):
    assert_browser_safe(_accepted_action_url(schema, url), allow_relative=True)


@settings(max_examples=300, deadline=None)
@given(url=URL_LIKE, column=st.sampled_from(["href", "action_url"]))
def test_notification_model_rejects_unsafe_links_from_every_writer(url, column):
    try:
        stored = getattr(Notification(**{column: url}), column)
    except ValueError:
        return
    assert_browser_safe(stored, allow_relative=True)


@settings(max_examples=300, deadline=None)
@given(url=URL_LIKE)
def test_footer_link_url_is_always_absolute_http(url):
    """Supporting invariant, unverified: footer links were already safe before #1470."""
    try:
        stored = FooterLinkCreate(title_zh="連結", url=url).url
    except ValidationError:
        return
    assert_browser_safe(stored, allow_relative=False)


@settings(max_examples=100, deadline=None)
@given(path=st.from_regex(r"\A/[a-z0-9_\-]{1,12}(/[a-z0-9_\-]{1,12}){0,3}(\?[a-z]=[0-9]{1,3})?\Z"))
def test_plain_site_paths_still_accepted(path):
    assert _accepted_action_url(NotificationCreate, path) == path
