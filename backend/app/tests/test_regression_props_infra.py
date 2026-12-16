"""Property regressions for infrastructure glue.

- PR #8: the roster scheduler split REDIS_URL by hand, so any URL with a
  password (redis://:pw@host:port/db) produced a wrong host/port and no auth.
- #1572: the password reached RedisJobStore still percent-encoded, so one with
  a reserved character (@ : / # % ?) failed auth in the scheduler alone.
- PR #211: the roster SIS-refresh audit log wrote plaintext std_pid into
  audit_logs.old_values/new_values. Only the `redact_dict_pii` helper is
  pinned here; the roster_service call site is not driven.
"""

from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import quote

import pytest
import redis
from apscheduler.jobstores.memory import MemoryJobStore
from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.pii_crypto import redact_dict_pii
from app.services import roster_scheduler_service

pytestmark = [pytest.mark.unit, pytest.mark.slow]

HOSTS = st.from_regex(r"\A[a-z][a-z0-9\-]{0,10}(\.[a-z]{2,5}){0,2}\Z")
PORTS = st.integers(1, 65535)
# RFC 3986 unreserved characters need no percent-encoding in the userinfo part.
PLAIN_PASSWORDS = st.text(alphabet=st.sampled_from("abcXYZ0129-._~"), min_size=1, max_size=16)


def _job_store_kwargs(host, port, password, db):
    auth = f":{quote(password, safe='')}@" if password is not None else ""
    url = f"redis://{auth}{host}:{port}/{db}"
    with (
        patch.object(roster_scheduler_service, "settings", SimpleNamespace(redis_url=url)),
        patch.object(roster_scheduler_service, "RedisJobStore", side_effect=lambda **_: MemoryJobStore()) as job_store,
    ):
        roster_scheduler_service.RosterSchedulerService()
    return job_store.call_args.kwargs


@settings(max_examples=200, deadline=None)
@given(host=HOSTS, port=PORTS, password=st.one_of(st.none(), PLAIN_PASSWORDS), db=st.integers(0, 15))
def test_scheduler_job_store_connects_where_redis_url_points(host, port, password, db):
    kwargs = _job_store_kwargs(host, port, password, db)
    assert (kwargs["host"], kwargs["port"], kwargs["password"]) == (host, port, password)


@settings(max_examples=200, deadline=None)
@given(password=st.text(alphabet=st.characters(min_codepoint=0x21, max_codepoint=0x7E), min_size=1, max_size=24))
def test_scheduler_gets_the_same_password_redis_from_url_decodes(password):
    url = f"redis://:{quote(password, safe='')}@redis:6379/0"
    expected = redis.connection.parse_url(url)["password"]
    assert expected == password
    assert _job_store_kwargs("redis", 6379, password, 0)["password"] == expected


PII_VALUES = st.one_of(st.from_regex(r"\A[A-Z][12][0-9]{8}\Z"), st.none(), st.just(""))


@settings(max_examples=200, deadline=None)
@given(
    data=st.dictionaries(
        st.sampled_from(["std_pid", "std_cname", "std_stdcode", "trm_depno"]),
        st.one_of(PII_VALUES, st.text(max_size=6)),
        max_size=4,
    )
)
def test_audit_snapshots_never_carry_a_national_id(data):
    before = dict(data)
    redacted = redact_dict_pii(data)

    assert data == before
    pid = before.get("std_pid")
    if pid:
        assert redacted["std_pid"] != pid
    assert {k: v for k, v in redacted.items() if k != "std_pid"} == {k: v for k, v in before.items() if k != "std_pid"}
