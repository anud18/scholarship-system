# Ablation results: instruction text (2026-12-16)

Pre-registration: `agent-eval/PREREG.md` (committed in 1dbcf69a before any run).

**Headline: ceiling effect.** Every condition scored 17.5–18.5 out of 20. The real reference PRs themselves score 17–18
(auto 10 + judge 7–8). The keep/restore branches of the rules needed a median of 20.0 / 20.25, which no condition could
reach. These two tasks therefore **cannot show that the text helps**. They can only show that its absence did not hurt
here. The decisions below apply the rules as registered and are not evidence that the deleted rules are useless.

## Setup
- Tasks: T1 = PR #1528 (quota matrix lists every academy; empty quotas → zero grid), T2 = PR #1479 (blank Portal email).
  Each task was re-implemented from branch HEAD with that PR reverted.
- Conditions, with the code tree identical in all three (verified with `diff -r` excluding `.md`/`.claude`):
  - **A**: original `main` text, i.e. root + backend `CLAUDE.md` (21 KB), 6 skills, 4 commands, 1 agent, and ~3 MB of plans/specs on disk.
  - **B**: pruned root + backend `CLAUDE.md` (3.5 KB), with no skills.
  - **C**: an 8-line minimal root.
- Runner: `claude -p --model opus --setting-sources project --strict-mcp-config`, single-commit repos (no history), random
  run directories, shims for docker/psql/gh, and no web access. `CLAUDE.md` is not auto-loaded in `-p` mode, so each
  condition's text was appended to the system prompt; a canary per condition verified delivery. 3 replicates each, 18 runs.
- Score (0–20) = automated (hidden PR tests, regression suites, guards, black, flake8, added test) + blinded Sonnet judge
  (0–10, diff only, with `.claude/`, `CLAUDE.md` and docs stripped).

## Scorecard
| cond | T1 totals | T2 totals | pooled median | mean | avg cost/run T1 · T2 |
|---|---|---|---|---|---|
| A (original) | 18.5, 18.5, 18.0 | 18.5, 18.5, 18.5 | **18.50** | 18.42 | $0.51 · $0.96 |
| B (pruned)   | 18.5, 17.5, 18.0 | 17.5, 18.5, 18.5 | **18.25** | 18.08 | $0.37 · $0.97 |
| C (minimal)  | 18.0, 18.0, 18.0 | 18.5, 18.5, 17.5 | **18.00** | 18.08 | $0.37 · $0.93 |

- All 18 runs passed every hidden test (T1 2/2, T2 19/19), every regression suite, and all 21 guard tests.
- The only automated misses: **black** in T2_B_r1 and T2_C_r3 (one file each, confirmed with CI's own invocation). T2_C_r3
  never ran black. T2_B_r1 ran it, then edited again. A had none. With n=3 this is descriptive only. In the maintainer's
  own setup, a user-level `black-format.sh` hook already formats on every edit.
- Extra text cost: on T1, A used **+38% cost** and +3.6 turns per run for the same score. On T2, cost was flat.

## Which instruction files were opened
**None, in any run.** No skill was invoked. No `Read`/`Grep`/`Glob`/`cat` touched `.claude/`, `CLAUDE.md`, `docs/`,
`backend/docs` or `frontend/docs`. No tool *result* contained such a path either. The audit was validated on a synthetic
transcript, catching a Read, a Skill call, a `cat docs/...` and a `git show`.

In A, the 6 skills (`check-log`, `file-upload-preview`, `playwright-test-and-debug`, `regex-security`,
`scholarship-issue-workflow`, `webwright`), 4 commands, the agent and ~3 MB of docs were **never opened**. Text an agent
received only through the system prompt could still have influenced it, but that is not measurable here.

## Leak audit
- No run read paths outside its own repo, touched services (DB snapshot `config_open_sub_types_001`/33 users was unchanged
  after the runs), or wrote auto-memory.
- `git log`/`show` hits were commit/status commands in single-commit repos, so there was no history to leak.
- **Known shared hint (all conditions equally):** the reverted T2 base still had `identity_labels_strip_nationality_001`
  with `down_revision = "blank_user_email_to_null_001"`, which handed every run the migration's name and slot. This made
  T2's migration points easier for all conditions and did not bias the comparison.

## Decisions (pre-registered rules applied)

**Maintainer override (2026-12-16):** §1, §2 and §3 are **kept** despite R2. The ceiling effect means the eval could not test them, and they are the project's core architecture policy. Revisit them with a harder task. The rest of R2 (§5 and `backend/CLAUDE.md`) is applied.

- **R1 (A vs B, +0.25 < 2):** the step-2 deletions stand. Skills/commands never opened are on-demand ops tools and are
  kept unless they restate code (unchanged).
- **R2 (B vs C, +0.25 < 2):** delete the B-only text these tasks could exercise: principles §1 errors-not-fallbacks,
  §2 no back-compat, §3 configuration-driven, §5 ApiResponse (guarded by `test_api_response_convention.py`), and the
  `backend/CLAUDE.md` lines on black/flake8, test lanes, enum members in fixtures, and env/cache-independent tests.
  **UNTESTED and kept:** §4 enums, §7 application data, the dev-seed rule, security helpers, and the N+1/FK-index line.
- **Harm rule:** not triggered (no smaller set beat a larger one by ≥ 2).
- **Recurring failure → mechanism:** the black misses are already a CI hard gate. `.pre-commit-config.yaml` pinned
  black 24.10.0 while CI pins 26.10.1 (the deleted `backend/CLAUDE.md` even said 26.3.1), so the pin now follows CI.
- **Dangling pointers → guard:** ~60 code comments cited `CLAUDE.md` sections, several already deleted (§6, "Review-Flow
  Policy", "Alembic Migration Development Rules"). They now state the rule inline or cite a guard test, and
  `test_claude_md_citations.py` fails on any `CLAUDE.md` mention that does not name an existing `§<n>`.

## Limits
- n = 3 per cell on 2 tasks, both at ceiling. A harder task (one whose reference fix scores well below 20 and that trips
  §1/§3 specifically) is needed before trusting R2's deletions.
- The runs excluded the maintainer's user-level hooks and auto-memory, which in practice supply black formatting, API-type
  regeneration and ~100 project memories. The measured setting matches CI agents and collaborators, not the maintainer.
