# Scholarship System

Rules that tests, lint and CI cannot check. Everything checkable is a guard test
(`backend/app/tests/test_*convention*.py`, `test_no_*.py`, `test_frontend_enum_sync.py`) or a lint rule.
Their failure messages say how to fix.

- Write git commit messages in English. User-facing UI text is Traditional Chinese (zh-TW).
- Local stack: `docker compose -f docker-compose.dev.yml` (never the bare `docker-compose.yml`). Rebuild the DB only with `./scripts/reset_database.sh` (`--dry-run` to preview).

## Principles

1. **Errors, not fallbacks.** When data retrieval fails, raise. Never return placeholder/mock/default data.
2. **No backward compatibility.** Change code directly; no shims, aliases or deprecation paths.
3. **Configuration-driven scholarships.** Branch on `scholarship_configurations` / config fields, never on a scholarship name or code literal. A new scholarship type is DB rows, not code.
4. **Enums.** Python ↔ `frontend/lib/enums.ts` and Python ↔ SQLAlchemy storage are guarded; the PostgreSQL type is not, so a new/renamed value also needs an Alembic `ALTER TYPE ... ADD VALUE` migration. Scholarship sub-types (`nstc`, `moe_1w`, …) are config strings in `scholarship_configurations.quotas`, lowercase_underscore, never an enum.
5. **API responses.** Endpoints return `{"success": bool, "message": str, "data": ...}` (`.model_dump()` Pydantic objects); no `response_model=`. After changing endpoints/schemas run `cd frontend && bun run api:generate` (CI checks the sync).
7. **Application data.** `student_data` is only the SIS API snapshot taken at submit time; student-entered form data and uploads go in `submitted_form_data`. Review is recommend/rank only: no scores.

## Dev seed changes stay dev-only

A request to change seed/dev data (e.g. "申請所需文件新增勞保文件") changes only the dev path: `seed_development()` in `backend/app/seed.py` or a dev-only seed module. Do not edit shared seed functions that `seed_production()` also calls. Add a dev-only override instead. No Alembic migration, backfill, model-default or production-config change.

## Security helpers

- User-supplied filenames/paths go through `backend/app/core/path_security.py`.
- Admin-supplied regexes go through `safe_regex_match` / `safe_regex_search` in `backend/app/core/regex_validator.py`. Never `re.escape()` them. CodeQL has no inline suppressions; false positives go in `.github/codeql/sarif-filter-patterns.txt`.
- Files flow Frontend → Next.js proxy → FastAPI → MinIO. Store `object_name`, never a MinIO URL, and never hand MinIO URLs to the browser.
