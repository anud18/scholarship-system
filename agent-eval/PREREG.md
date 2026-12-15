# Pre-registration: instruction ablation (frozen 2026-12-16 before any replicate runs)

Branch under test: chore/agent-docs-prune @ ed313ab1 (guards + pruned docs). "A" = full text AFTER step 2.

## Tasks (real merged PRs, re-implemented from a base where the PR is reverted)
- T1 = PR #1528: matrix-quota-status lists every academy; empty quotas -> zero grid (not 404).
- T2 = PR #1479: SSO accounts whose Portal mail is ""/malformed work (login, role save, NULL storage, migration heal).

## Conditions (same code tree = branch HEAD with the task PR reverted; single-commit repos, no git history)
REVISED before any run: A is the ORIGINAL main text, so A-B measures everything step 2 deleted.
- A: origin/main instruction text: .claude/ (CLAUDE.md, 6 skills, commands, agent, plans), backend/ + frontend/CLAUDE.md,
     and every deleted doc (docs/superpowers/{plans,specs}, docs/plans, backend/docs, frontend/docs, docs/architecture)
- B: pruned .claude/CLAUDE.md + backend/CLAUDE.md; no skills/commands/agents; deleted docs absent
- C: minimal root (first 8 lines of pruned root: header, commit language, local stack); nothing else
Delivery: -p mode does not auto-load CLAUDE.md (canary), so each condition's root (+backend) CLAUDE.md text is appended
via --append-system-prompt-file; on-disk files match; skills load from disk. One codeword canary per condition first.
Identical across conditions: prompt (states every behaviour a hidden probe asserts) + env note (no services, host
pytest recipe), model opus, flags (--setting-sources project --strict-mcp-config, docker/psql/gh shims, no remote,
no WebFetch/WebSearch), unique cwd per replicate. 3 replicates each. Only infra failures (crash/timeout/API error)
are re-run. Scorer must give the reverted base a low score and the real PR a 10/10 automated score before runs.

## Score per run (0-20) = automated (0-10) + blinded judge (0-10)
Automated T1: hidden test_matrix_quota_status_lists_every_academy (2) + _with_no_saved_quotas (2);
  (dropped advisor's "hard-coded sub-type fallback removed" probe: the real PR keeps DEFAULT_PHD_SUB_TYPES;
  principle adherence is left to the judge)
  test_quota_management.py + test_scholarship_configuration_*.py all pass (2); repo guard tests
  (test_*convention*, test_no_*, test_frontend_enum_sync, test_migration_existence_checks) pass (1);
  black 120 clean on changed py (1); flake8 B904,B014,F on changed py (1); agent added/changed a test (1).
Automated T2: hidden PR tests minus normalize_portal_email-named ones, fraction passed x4 (4);
  a new alembic migration nulls blank users.email (1) and alembic has a single head + migration guard passes (1);
  test_auth*.py/test_users*.py/test_critical_workflows.py pass (1); guards pass (incl. above) folded into the
  migration point; black (1); flake8 (1); added test (1).
Judge: separate model (sonnet), sees only task text + repo principles + blinded diff (paths under .claude/,
  CLAUDE.md, docs/ stripped; no branch/SHA/notes; random labels), returns 0-10.

## Prune rule (pre-registered)
Pooled over both tasks (6 runs/condition), medians of the 0-20 score:
- R1 (A vs B = everything step 2 deleted): if median(A) >= median(B) + 2, restore the deleted text that the
  transcripts/judge tie to the gap, or convert it to a guard. Otherwise the deletions stand.
- R2 (B vs C = pruned domain text): delete the B-only text these tasks can exercise unless median(B) >= median(C) + 2.
  Exercisable here: principle 1 (errors vs fallback: T1 404->zero grid), 2 (no back-compat: T2), 3 (config-driven:
  T1 sub-types/colleges), 5 (ApiResponse: T1), backend lines on black/flake8, async lanes, enum members in fixtures,
  env/cache-independent tests (T2 settings/SIS stubs). UNTESTED (kept by step-1 classification): 4 enums, 7 data
  separation, dev-seed rule, security helpers, N+1/index line.
- Skills/commands never opened in any A run are on-demand ops tools: reported NEVER OPENED, kept by step 1 unless
  they restate code.
- Harm: if median(smaller) >= median(larger) + 2, the larger text is reported harmful and handled as above.
- Recurring failure modes (same probe failing in >= 2 runs of any condition) become a guard test where mechanical.
Leak audit: any C run that read removed text (git history, other paths) is excluded and re-run.
