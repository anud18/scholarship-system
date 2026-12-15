# Backend

- CI hard-gates `black==26.3.1 --line-length=120` and `flake8 app --select=B904,B014 --max-line-length=120`. Run both before pushing.
- `async def` tests run in the CI integration lane; sync tests run in unit.
- In-memory test fixtures hold exactly what you pass. Pass enum members (`ApplicationStatus.submitted`), not `.value`, or model predicates silently mismatch.
- Don't let assertions depend on env or cache. Settings have non-None defaults, so `monkeypatch` the setting you assert on. CI has no Redis, so clear `@cached` state in an autouse fixture.
- To find an N+1, check loops that read to-one relationships; `joinedload` them. PostgreSQL doesn't index FKs, so declare indexes for hot-path filters in the model's `__table_args__`.
