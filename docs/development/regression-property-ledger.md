# Regression property ledger

Every merged fix PR (409 as of 2026-12-16), each with a bucket. The ones whose
bug is an invariant over generated inputs have a Hypothesis property in
`backend/app/tests/test_regression_props_*.py`; the rest say why not.

A PR is a "fix PR" when its title or branch says fix / hotfix / bug / 修.
Buckets come from the touched files first (no `backend/app` or `frontend`
source → infra; frontend source only → frontend), then title patterns (lint,
logging, envelope, import sweeps), then a hand label. Only the "covered",
"partly covered" and "not written yet" rows were read at diff level; every
"Triaged as …" row was labelled from its title and touched-file list, so a
property-shaped bug may still hide in one of them.

## Rules the properties follow

- The property states the invariant the bug violated, not the fixed code's
  implementation, and every module docstring names the PR(s) it guards.
- Each PR's guarding property was proven to bite: either the production file
  was swapped back to the fix's parent revision (`git show <fix>^:path`) and
  the test failed, or — when that revision no longer imports against today's
  code — the fix was re-broken by a one-line mutation in a file the PR itself
  changed, and the test failed. The "Note" column says which. A few
  supporting properties (marked "unverified" in their docstrings) also pass on
  the pre-fix code; they pin neighbouring behaviour, not the bug.
- Pure functions or stand-in sessions only; no `db` fixture under `@given`.
- Marked `unit` + `slow`. The per-PR unit lane (`-m "not integration and not
  asyncio"`) does not exclude `slow`, so these run on every PR (~65 s total),
  with a fresh random seed each run.

## Latent bugs the properties found (unfixed, `xfail(strict=True)`)

| Test | Bug |
|---|---|
| `test_regression_props_bank_account.py::test_an_admin_correction_wins_over_a_legacy_flat_account_number` | On an application whose form data keeps `account_number` FLAT (outside `fields`), an admin's 郵局帳號 correction is written to `fields.postal_account`, but `submitted_bank_account` reads the flat `account_number` first — the roster keeps paying the old account. |
| `test_regression_props_infra.py::test_scheduler_decodes_percent_encoded_redis_passwords` | `RosterSchedulerService` passes `urlparse(REDIS_URL).password` without percent-decoding; `app/core/cache.py` uses `redis.from_url`, which decodes. A Redis password with `@ : / # % ?` would authenticate everywhere except the roster scheduler. |

Fixing either flips its test to XPASS, which fails the suite — drop the
`xfail` marker in the same change.

## Covered fixes whose PR title is not "fix"

| PR | Commit | Property file |
|---|---|---|
| #1206 | 1ca481f8, 1ee69336 (duplicate ZIP entry names) | `filenames` |
| #1456 | 5ed77e51 (Excel illegal characters / cell-length limit) | `excel_safety` |

## Frontend

68 frontend-only fix PRs are listed below without properties: the frontend has
no property-testing library. Adding `fast-check` as a devDependency would make
the pure ones (formatters, mask/URL validators, preference ordering) testable
the same way.

| Bucket | PRs |
|---|---|
| Covered by a property (bite verified) | 34 |
| Partly covered (helper or follow-up only) | 4 |
| Property-shaped but not written yet | 10 |
| Superseded or reverted | 3 |
| Triaged as endpoint / DB-flow bug | 62 |
| Triaged as authorization | 9 |
| Triaged as response / display shape | 21 |
| Triaged as copy and labels | 8 |
| Triaged as reference data | 4 |
| Triaged as performance | 3 |
| Triaged as logging (guarded by AST invariant tests) | 14 |
| Triaged as lint / exception chaining (guarded by CI flake8) | 10 |
| Triaged as error-detail sanitising (guarded by AST leak invariant) | 5 |
| Triaged as import / attribute errors | 3 |
| Frontend-only (needs fast-check, not installed) | 68 |
| No application logic changed (CI / infra / tests / seed / docs) | 151 |
| **Total fix PRs** | **409** |

## Covered by a property (bite verified) (34)

| PR | Title | Note |
|---|---|---|
| #8 | Fix/redis-url-parsing | infra — pre-fix swap fails |
| #28 | fix: correct application submission enum comparison bugs | application_model — mutation fails |
| #29 | fix: respect sub-type preference order in auto-allocation | distribution — mutation fails |
| #43 | fix: surface partial_approved in professor view and rename label to 部分同意 | review_status — mutation fails |
| #183 | fix(review): gate status approval on configured pipeline (closes #182) | review_status — mutation fails |
| #473 | fix(schemas): use alias for leading-underscore metadata fields (closes #459) | schemas — pre-fix schema raises NameError at import |
| #483 | test+fix(roster): pin validate_roster_consistency + fix None-amount crash | roster — mutation fails |
| #781 | fix: apply 學號_姓名_ prefix to individual files inside export ZIP (#62) | filenames — mutation fails |
| #819 | fix(roster): store national ID (std_pid) in payment_roster_items, not student number | roster — mutation fails |
| #836 | fix(ci): hard-gate backend test suites; fix roster-period-dates condition order (#834) | academic_period — pre-fix swap: 3 of 4 properties fail |
| #845 | fix(application): reject "general" sub-type fallback for scholarships with real sub-types | distribution_outcomes — mutation fails (logic since moved to application_builder) |
| #871 | fix: two real bugs (whitelist parser, renewal-review validator) + unit contract updates | imports (whitelist: pre-fix swap fails) + schemas (renewal dates: mutation fails) |
| #920 | fix: 造冊生成後學生領取月份數沒有增加（match received-months by 學號） | roster — mutation fails |
| #1004 | fix(integrity): status-transition state machine + bank-correction original preservation | status_transitions — mutation fails |
| #1108 | fix(security): Excel formula injection + 3 mutation-guard gaps (#1081 G/H/I/K) | excel_safety — mutation fails |
| #1146 | fix: preserve text-cell formatting in batch import (leading zeros) | imports — mutation (drop dtype=object) fails |
| #1162 | fix: hard-block reviewer-rejected sub-types from scholarship distribution | distribution — mutation fails |
| #1187 | fix: skip funded renewals in distribution finalize downgrade | distribution_outcomes — mutation fails (guard since consolidated into _classify_outcome by #1554) |
| #1210 | fix(roster): specific missing-config exclusion reasons; missing bank account no longer excludes | roster — mutation fails |
| #1217 | fix: accept non-ASCII filenames in application file upload | filenames — pre-fix swap fails |
| #1233 | fix: resolve review status on split verdicts and require full sub-type coverage | review_status — pre-fix swap fails |
| #1242 | fix(distribution): 子類型代碼比對正規化，修正 staging 上「預設分發按了沒反應」 | distribution — mutation fails |
| #1244 | fix(distribution): 預設分發 plans against the screen, not the saved state | distribution + distribution_outcomes — mutation fails |
| #1247 | fix(roster): 造冊人數以「納入造冊」為準，排除原因改用繁體中文 | roster — mutation fails |
| #1254 | fix(#1223): security follow-ups — sub-threshold audit findings + response-header hardening | excel_safety (formula sweep + header row: mutation fails) + sql_guard (pre-fix swap of 549095d3 fails) |
| #1284 | fix(security): rebuild regex patterns from a character allowlist — real fix for the py/regex-injection FPs | input_errors — pre-fix swap fails |
| #1307 | fix: eliminate medium+ ZAP findings from input-validation gaps | input_errors — mutation fails |
| #1407 | fix(academies): remove duplicate academy code 8 (人社院) | academies — mutation fails |
| #1414 | fix: grey out 教授未推薦 cells, 學院推薦 ranking-only, remove college 審核操作 | distribution — mutation fails |
| #1439 | fix: enforce MOE-first preference in default distribution | distribution — mutation fails |
| #1470 | fix(security): block javascript:/data: notification links (stored XSS) | url_safety — pre-fix swap fails |
| #1471 | fix(security): reject unknown college_code on every admin user write path | academies — mutation fails |
| #1479 | fix: accept SSO accounts whose Portal record has no email | portal_email — pre-fix swap fails |
| #1554 | fix: sync application status when allocating after finalize | distribution_outcomes — mutation fails |

## Partly covered (helper or follow-up only) (4)

| PR | Title | Note |
|---|---|---|
| #211 | fix(pii): redact std_pid before writing roster audit log | infra — redact_dict_pii helper pinned (mutation fails); the roster_service call site is not driven |
| #1353 | fix: percent-encode Chinese filenames in Content-Disposition (example preview, whitelist export/template) | filenames — shared xlsx_attachment_response helper pinned (mutation fails); the two endpoints #1353 fixed inline are not driven |
| #1444 | fix: stop form-config prefill leaking one student's profile to others | bank_account — account-field priority (follow-up 76addac8, pre-fix swap fails); the form-config cache leak itself is not covered |
| #1445 | fix: stop form-config prefill leaking one student's profile (v1.2.0 hotfix) | same fix as #1444 (v1.2.0 hotfix) |

## Property-shaped but not written yet (10)

| PR | Title | Note |
|---|---|---|
| #805 | fix: sort renewal applications before new applications in Excel export and roster (#71) | ordering lives in SQL ORDER BY / export query; needs a DB-backed property |
| #908 | fix(review): show reviewers only sub-types the student applied for | reviewer sees only applied sub-types — DB query; candidate |
| #1089 | fix(student-portal): keep effective scholarships and 我的申請 visible after application deadline | post-deadline visibility — candidate (date-window property) |
| #1151 | fix: flag 休學/退學 students at import precheck and roster eligibility | 休學/退學 eligibility flag — candidate, not written |
| #1158 | fix: bucket professor review queue by review existence, not status | review-queue bucketing — candidate, needs fake review rows |
| #1218 | fix: stop duplicating application files on repeated draft saves | draft re-save idempotency — DB-backed; candidate |
| #1241 | fix: 管理員手動分發頁面每位學生都要有 正常／撤銷／停發 按鈕 | _holds_award legacy-cancel logic (button visibility) — candidate, not written |
| #1377 | fix: 學院匯出申請資料改為串流輸出，支援 GB 級 ZIP 下載 (#1376) | zip_stream sink — candidate (round-trip a streamed ZIP) |
| #1454 | fix: 儲存設定 no longer wipes example files and 學院匯出 settings | settings save merge — DB-backed; candidate |
| #1486 | fix: take 學院/系所 from the student's own SIS record (API 1) | college_display_number: API 1 code decides the college; number and name always describe the same college — candidate, not written |

## Superseded or reverted (3)

| PR | Title | Note |
|---|---|---|
| #1148 | fix: accumulate all roster exclusion reasons instead of overwriting | superseded by #1210 (missing bank account is no longer an exclusion reason) |
| #1199 | fix: don't block manual distribution on missing professor approval | superseded by #1414 (unreviewed sub-types are blocked again, by design) |
| #1337 | Revert "fix: 指導教授不在系統內時，申請不會被指派到教授" | revert of #1323 |

## Triaged as endpoint / DB-flow bug (62)

| PR | Title | Note |
|---|---|---|
| #2 | fix: resolve duplicate roster schedules and add regenerate UI | duplicate schedules — DB uniqueness |
| #3 | fix: auto-set scholarship_configuration_id and resolve async lazy loading errors | async lazy-load / FK auto-set |
| #89 | audit + bug hunt: 9 P1 fixes + 8 issue closures + Pydantic/datetime hygiene | bundle of endpoint fixes |
| #108 | fix(#106): catch ReviewPermissionError → 403 instead of 500 | exception → 403 mapping (example test) |
| #112 | fix(#93): rename status param shadow in POST/PUT professor-student endpoints | parameter shadowing in endpoint |
| #176 | fix(cache): cast ApplicationStatus enum to .value in scholarship_stats | enum serialisation in cached stats |
| #224 | fix(bank-verification): skip re-verifying applications with already-verified accounts (#217) | verification task skip — DB state |
| #378 | fix(nightly): E2E Full — withdraw NOT NULL crash + 3 spec-level bugs | NOT NULL crash on withdraw |
| #472 | fix(services): replace nonexistent UserRole.processor with super_admin (closes #462) | nonexistent enum member (AttributeError) |
| #664 | fix(api): implement ApplicationService.get_application_available_sub_types (closes #649 — 2 of 3 endpoints) | missing service method |
| #671 | fix(security): rate limit /portal-sso/verify (closes #641) | rate-limit wiring |
| #750 | fix(e2e): repair 4 nightly @nightly spec failures | nightly e2e repairs |
| #756 | fix(e2e): fix admin-returns 500 + professor-reject advisory-status regression | e2e regressions |
| #757 | fix(e2e): HTTP 200 for duplicate-application rejection + raise mock-SSO rate limit | duplicate-application HTTP code + mock rate limit |
| #758 | fix(e2e): fix 3 nightly test failures (dates, reviewer lazy-load, spec invariant) | e2e repairs (dates, lazy-load) |
| #762 | fix(schemas): add missing RevokeRequest and SuspendRequest | missing request schemas |
| #768 | fix(manual-distribution): restore revoke/suspend endpoints dropped in renewal merge | endpoints dropped in merge |
| #770 | fix(e2e): fix locked-roster fixture + add missing revoke/suspend model columns | missing model columns |
| #807 | fix(nightly): fix 3 E2E failures + Deployment Pipeline Docker build error | e2e + docker build |
| #813 | fix(college-review): surface professor-reviewed apps awaiting college sign-off | college list query filter |
| #816 | fix: review-stage on submit + college review-window handoff gap | review_stage on submit |
| #826 | fix(roster): correct simulate_roster_generation AttributeErrors (issue #825) | renamed-attribute AttributeErrors |
| #833 | fix(college-review): show all college applications regardless of review phase | college list query filter |
| #835 | fix(nightly-e2e): resolve student-history strict mode + roster download 500 | e2e + roster download 500 |
| #843 | fix: replace skipped duplicate-application test with API-layer guard tests (#839) | duplicate-application guard |
| #846 | fix(tests+schema): fix 6 CI failures exposed by continue-on-error gate | test repairs |
| #849 | fix(tests): resolve 5 pre-existing integration test failures | test repairs |
| #853 | fix(tests): align OCR test assertions with lazy-config service and security-hardened endpoint | test alignment |
| #854 | fix(tests): repair PaymentRoster/notification/review-gating/reference-data pre-existing failures | test repairs |
| #856 | feat(college-export): college 申請總表 — pick a department (and bundle same-name codes) | department picker export |
| #864 | fix(notifications): use scholarship_name in emails + add contract tests | renamed attribute in emails |
| #870 | fix(tests+model): move can_student_apply* to ScholarshipConfiguration; repair renewal tests | model method moved to configuration |
| #873 | fix: resolve latent renamed-attribute bugs (#859, #865) | renamed-attribute bugs |
| #885 | fix(applications): draft keeps uploaded files + inline document preview works | draft keeps uploads |
| #887 | fix(minio): clone bank document with correct CopySource API; stop writing placeholder | MinIO CopySource API usage |
| #890 | fix(applications): consolidate document enrichment to shared helper (4 paths dropped uploaded files) | document enrichment paths |
| #898 | fix+test: clear remaining orphaned deep-test failures (2 real bugs) + wire all into CI | orphaned deep tests |
| #946 | fix(e2e+api): clear nightly e2e-full failures; background the revoke/suspend admin email | e2e + background email |
| #952 | test(e2e)+fix(email): close 5 nightly coverage gaps; fix silent admin-notification email loss (#951) | silent email loss |
| #998 | fix(audit): wire audit logging into batch-import, whitelist, renewal; normalize revoke/suspend/restore | audit-log wiring for imports / revoke / suspend |
| #999 | fix(history): deleted-records policy, revocation fields, student-history soft-delete filter, review_stage guard | history soft-delete policy |
| #1000 | fix(resilience): MinIO orphan detection, audit-survival tests, evidence-table FK policies | orphan detection / FK policies |
| #1001 | fix(#966): make audit_logs append-only — DB trigger + ORM guard (G4) | DB trigger |
| #1002 | fix(audit): money-decision trail — allocation/finalize/ranking audits, restore linkage, history actor | audit rows |
| #1005 | fix(history): revocation context in 學生領取歷史 + categorized locked-roster removal reasons | history revocation context |
| #1009 | fix(review): audit-backed review version history + truthful decision_reason + silent-decision rows | review version history |
| #1010 | fix(audit): email-template change snapshots + PII key retention runbook | template change snapshots |
| #1052 | fix(roster): include all colleges when generating matrix roster without ranking_id | matrix roster query |
| #1103 | test(api): first HTTP-layer coverage for reviews + ranking_management — fixes 2 production 500s | endpoint 500s |
| #1118 | fix(api): 4 endpoint bugs surfaced by endpoint-coverage tests (#1112 #1113 #1115 #1117) | endpoint bugs |
| #1136 | fix: remove pagination cap on professor application list | pagination cap |
| #1144 | fix: record per-ranking allocated_count at distribution finalize | allocated_count write |
| #1147 | fix: verification mock reads mock SIS status instead of last digit | mock SIS status |
| #1215 | fix: link supplementary-import applications to scholarship configuration | supplementary import FK |
| #1227 | fix: fail-open scholarship filter, three always-500 endpoints, and silent config decryption failure | fail-open filter / 500s / decryption |
| #1323 | fix: 指導教授不在系統內時，申請不會被指派到教授 | advisor assignment when not in system |
| #1338 | fix: 指導教授不在系統內時申請不會被指派到教授；教授審核通知寄到兩個信箱（重提 #1323 + review 修正） | advisor assignment + dual-mailbox notification |
| #1384 | fix: 固定文件/固定欄位（系統預設）編輯儲存會 error | fixed-field save |
| #1418 | fix: require the 存摺封面 before 儲存個人資料 and 提交申請 | submit gate on passbook cover |
| #1477 | fix: refresh the application's 存摺封面 when the profile document is replaced | passbook cover refresh |
| #1484 | fix: resync missing SIS term data (系所/年級) of application snapshots | SIS term resync |
| #1520 | fix(exports): show each application's effective 郵局帳號 and 指導教授 | effective account/advisor in exports (reader priority covered under #1444) |

## Triaged as authorization (9)

| PR | Title | Note |
|---|---|---|
| #936 | fix(security): patch privilege escalation, XSS, and secret/token leakage | privilege escalation / XSS / secret leakage |
| #1035 | fix(college-review): scope rankings by college_code so each college keeps its own (issue #1034) | college-scoped rankings |
| #1105 | fix(reviews): enforce authorization scoping on review endpoints (#1081 A/B) | review endpoint scoping |
| #1106 | fix(authz): cross-college IDOR + per-student document gate (#1081 C/D/E/F) | cross-college IDOR |
| #1126 | Fix batch-import 下載範例 (template download) and open batch import to admin | batch import role + template download |
| #1195 | fix(renewal-import): restrict 匯入續領生 to admin/super_admin only | renewal import role |
| #1222 | fix(security): close auth bypass, roster PII exposure and file-proxy XSS ahead of vulnerability scan | auth bypass / PII / file-proxy XSS |
| #1268 | fix(authz): superadmin 補齊 admin 的所有權限 | super_admin parity |
| #1406 | fix(security): scope 補件 requests and review-status to the caller's applications | 補件 scoping |

## Triaged as response / display shape (21)

| PR | Title | Note |
|---|---|---|
| #103 | fix(#91): wire college_review_end through ranking detail (BE + FE) | field missing from response |
| #342 | fix(college-review): show ranking deadline banner immediately on 學生排序 entry | deadline field exposure |
| #648 | fix(admin): return 501 for broken scholarship-email-templates endpoints (#647) | endpoint stubbed to 501 (no behaviour to generalise) |
| #650 | fix(api): return 501 for 3 endpoints calling missing service methods (#649) | endpoint stubbed to 501 (no behaviour to generalise) |
| #652 | fix(api): 501 for scholarship_management.py async-on-sync-session endpoints (#651) | endpoint stubbed to 501 (no behaviour to generalise) |
| #764 | chore(api): wrap raw-list returns in ApiResponse format | response-envelope shape, not a value property |
| #767 | fix(api): standardize delete_configuration to return ApiResponse format | response-envelope shape, not a value property |
| #783 | feat(api): wire bulk-approve + doc-cancel to frontend SDK; remove replaced send-test endpoint | SDK wiring |
| #824 | fix(api): wrap reference_data endpoints in ApiResponse envelope (CLAUDE.md §5) | response-envelope shape, not a value property |
| #828 | fix(api): wrap nycu_employee endpoints in ApiResponse envelope (CLAUDE.md §5) | response-envelope shape, not a value property |
| #858 | fix(applications): correct broken get_applications_for_review response builder | response builder |
| #1036 | fix: honest roster regeneration response + structured config FKs (#1033) | regeneration response |
| #1159 | fix: show professor-centric 待審核/已審核 status in professor review list | professor-centric status label |
| #1205 | fix: empty nationality/identity column in college application list | enricher column |
| #1209 | fix: empty nationality/identity column in college ranking table | ranking table column |
| #1248 | fix(application-detail): show 指導教授 values and stop 郵局帳號 duplicating | application detail fields |
| #1386 | fix(student): show configuration name on 我的申請紀錄 cards | card field |
| #1392 | fix(ui): render admin-edited 固定欄位 text in the student application wizard | wizard text |
| #1528 | fix: show every college in admin 名額管理 quota matrix | quota matrix rows |
| #1530 | fix: stop sending student names in college ranking import | import payload |
| #1557 | fix: show distribution labels in admin application list | list labels |

## Triaged as copy and labels (8)

| PR | Title | Note |
|---|---|---|
| #30 | fix: improve UI text across student and admin panels | UI text |
| #42 | fix: show empty-state when no eligible scholarships on apply tab | empty state |
| #46 | fix: clarify UI labels for distribution table and PhD master school field | labels |
| #1098 | fix: rename system name from 簽核 to 審核 across frontend, backend, and docs | system name |
| #1194 | fix: explain 1/0 checkmark semantics in batch-import template sub-type columns | template help text |
| #1201 | fix: update moe_1w short labels to 教育部(5000) and consolidate label maps | short labels |
| #1271 | fix: change default roster unit column from 次 to 元 | unit column |
| #1513 | fix: drop 目前有中華民國國籍生 suffix from std_identity 3/4 labels | identity labels |

## Triaged as reference data (4)

| PR | Title | Note |
|---|---|---|
| #905 | fix(dev): dev profile email domain dev.local → dev.example.com (login was broken) | dev email domain |
| #1182 | fix: align SIS numeric academy codes 2/3/5 and unify manual-distribution college labels | academy codes 2/3/5 (reference data) |
| #1211 | fix: resolve 未知入學方式 by hardcoding NYCU std_enrolltype reference values | enroll-type reference values |
| #1396 | fix(academies): align college code table with SIS 學院代碼表 | academy table aligned to SIS |

## Triaged as performance (3)

| PR | Title | Note |
|---|---|---|
| #1188 | fix: run batch-import SIS lookups concurrently to stay inside proxy window | concurrent SIS lookups |
| #1402 | fix(college-ranking): speed up opening a ranking in 學院 學生排序 | ranking open speed |
| #1405 | fix(college-review): speed up the 學院 申請審核 application list | review list speed |

## Triaged as logging (guarded by AST invariant tests) (14)

| PR | Title | Note |
|---|---|---|
| #681 | fix(logging): preserve tracebacks in 4 stragglers missed by sweep | logging / observability; guarded by AST traceback invariant tests |
| #688 | fix(logging): drop redundant logger.error(traceback.format_exc()) (6 sites) | logging / observability; guarded by AST traceback invariant tests |
| #696 | sec(logging): preserve traceback for 3 logger.error sites passing exception as positional arg | logging / observability; guarded by AST traceback invariant tests |
| #698 | sec(logging): preserve traceback for 5 logger.warning sites in utils/core/db | logging / observability; guarded by AST traceback invariant tests |
| #699 | sec(logging): preserve traceback for 14 logger.warning sites in services/ | logging / observability; guarded by AST traceback invariant tests |
| #701 | sec(logging): preserve traceback for 8 logger.warning sites in core/cache.py | logging / observability; guarded by AST traceback invariant tests |
| #702 | sec(logging): preserve traceback for 28 logger.warning sites in endpoints/ | logging / observability; guarded by AST traceback invariant tests |
| #725 | fix(observability): replace pass-only broad-except with debug/warning logs | logging / observability; guarded by AST traceback invariant tests |
| #726 | fix(observability): add logger.exception before 5xx HTTPException in broad-except handlers (28 sites) | logging / observability; guarded by AST traceback invariant tests |
| #728 | fix(observability): replace root-logger calls with module logger (7 sites) | logging / observability; guarded by AST traceback invariant tests |
| #822 | fix(notifications): log queue processing failures with full traceback | logging / observability; guarded by AST traceback invariant tests |
| #840 | fix(roster-download): thread trace_id into log lines to surface nightly 500 root cause | logging / observability; guarded by AST traceback invariant tests |
| #880 | fix(roster): preserve traceback in export-dir warning (WARNING-traceback invariant) | logging / observability; guarded by AST traceback invariant tests |
| #1516 | chore: silence pypdf auto-repair warnings in backend logs | logging / observability; guarded by AST traceback invariant tests |

## Triaged as lint / exception chaining (guarded by CI flake8) (10)

| PR | Title | Note |
|---|---|---|
| #362 | fix(ci): unbreak main — black-format 4 files + drop bogus email test case | lint / exception-chain hygiene; guarded by CI flake8 + B904 gate |
| #489 | fix(core): drop unused asyncio import in cache.py | lint / exception-chain hygiene; guarded by CI flake8 + B904 gate |
| #499 | fix(core): preserve exception chains in security + regex_validator | lint / exception-chain hygiene; guarded by CI flake8 + B904 gate |
| #512 | fix(system-settings): clear 8 B904 exception-chain violations | lint / exception-chain hygiene; guarded by CI flake8 + B904 gate |
| #513 | fix(endpoints): bulk B904 sweep — clear 78 exception-chain violations | lint / exception-chain hygiene; guarded by CI flake8 + B904 gate |
| #514 | fix(backend): AST-driven B904 sweep — backend B904 count → 0 | lint / exception-chain hygiene; guarded by CI flake8 + B904 gate |
| #516 | fix(backend): clear unbound-except B904 sites (follow-up to #514) | lint / exception-chain hygiene; guarded by CI flake8 + B904 gate |
| #517 | fix(backend): clear remaining bugbear violations — B007, B010, B017 (6 sites) | lint / exception-chain hygiene; guarded by CI flake8 + B904 gate |
| #818 | fix(ci): unblock checks — copy-pdf-worker EPERM + black-format seed.py | lint / exception-chain hygiene; guarded by CI flake8 + B904 gate |
| #876 | fix(lint): drop redundant PermissionError in except (B014) from #874 | lint / exception-chain hygiene; guarded by CI flake8 + B904 gate |

## Triaged as error-detail sanitising (guarded by AST leak invariant) (5)

| PR | Title | Note |
|---|---|---|
| #717 | fix(SECURITY): sanitize RosterGenerationError 500 detail + extend AST leak invariant | error-detail sanitisation; guarded by AST leak invariant |
| #721 | fix(SECURITY): sanitize IntegrityError + raw form-data leaks in applications.py (3 sites) | error-detail sanitisation; guarded by AST leak invariant |
| #722 | fix(SECURITY): sanitize exception leaks in pre_authorization + applications (6 sites) | error-detail sanitisation; guarded by AST leak invariant |
| #724 | fix(security): sanitize 3 HTTPException detail leaks in minio_service.py | error-detail sanitisation; guarded by AST leak invariant |
| #1275 | Potential fix for code scanning alert no. 18: Information exposure through an exception | error-detail sanitisation; guarded by AST leak invariant |

## Triaged as import / attribute errors (3)

| PR | Title | Note |
|---|---|---|
| #366 | fix(nightly): repair 3 broken test imports + matching production import | import error; caught by module import / collection |
| #484 | fix(admin): add missing sqlalchemy.func import in email_templates endpoint | import error; caught by module import / collection |
| #776 | fix(manual-distribution): add missing joinedload import | import error; caught by module import / collection |

## Frontend-only (needs fast-check, not installed) (68)

| PR | Title | Note |
|---|---|---|
| #33 | fix: improve student scholarship application UI | frontend-only fix; property tests need fast-check (not installed) |
| #54 | fix(frontend): allow dots in preview/download proxy fileId validation (closes #53) | frontend-only fix; property tests need fast-check (not installed) |
| #84 | fix: remove 1500ms SSO redirect delay, fix variable shadowing, dynamic CSP portal host (#80) | frontend-only fix; property tests need fast-check (not installed) |
| #86 | Phase 2 Monitoring Stack Fix — alert pipeline + deploy unblock + 13 content fixes | frontend-only fix; property tests need fast-check (not installed) |
| #87 | fix(professor-ui): empty-subTypes fallback + mobile card layout + footer cleanup | frontend-only fix; property tests need fast-check (not installed) |
| #88 | fix(i18n): translate student-side hardcoded zh strings to en | frontend-only fix; property tests need fast-check (not installed) |
| #119 | fix(#63): lock ranking edits/imports for non-admins after deadline | frontend-only fix; property tests need fast-check (not installed) |
| #220 | fix(api): replace any types in lib/api/client.ts with proper structural types | frontend-only fix; property tests need fast-check (not installed) |
| #221 | fix(debug-panel): remove all any types | frontend-only fix; property tests need fast-check (not installed) |
| #227 | fix(batch-import-panel): remove all any types | frontend-only fix; property tests need fast-check (not installed) |
| #243 | fix(types): repair TS strict regressions in batch-import-panel + debug-panel | frontend-only fix; property tests need fast-check (not installed) |
| #497 | fix(form-data): render nested object form values as JSON, not [object Object] | frontend-only fix; property tests need fast-check (not installed) |
| #498 | fix(application-detail-dialog): render nested form values as JSON (follow-up to #497) | frontend-only fix; property tests need fast-check (not installed) |
| #507 | fix(roster): stop hardcoding "monthly" roster_cycle when generating from UI | frontend-only fix; property tests need fast-check (not installed) |
| #509 | fix(file-upload): break useEffect infinite render loop | frontend-only fix; property tests need fast-check (not installed) |
| #510 | fix(user-edit-modal): break useEffect array-prop render loop (same root cause as #509) | frontend-only fix; property tests need fast-check (not installed) |
| #519 | chore(admin-scholarship-dashboard): type 2 `any` sites + fix latent undefined-pass bug | frontend-only fix; property tests need fast-check (not installed) |
| #540 | fix(frontend): enhanced-admin-dashboard 11 any-types + 5 latent display bugs (task #14) | frontend-only fix; property tests need fast-check (not installed) |
| #546 | chore(frontend): type 5 any sites in admin-scholarship-management + 2 latent fixes (task #14) | frontend-only fix; property tests need fast-check (not installed) |
| #633 | chore(frontend): narrow lib/utils any + fix getTranslation return-type bug | frontend-only fix; property tests need fast-check (not installed) |
| #672 | fix(types): reconcile DashboardStats / SystemStats type drift (closes #642) | frontend-only fix; property tests need fast-check (not installed) |
| #690 | fix(types): remove duplicate UserListResponse interface declaration | frontend-only fix; property tests need fast-check (not installed) |
| #692 | fix(types): remove 7 duplicate interface declarations (-170 LOC) | frontend-only fix; property tests need fast-check (not installed) |
| #729 | refactor(admin-ts): narrow any → schema types + unknown (14 sites) | frontend-only fix; property tests need fast-check (not installed) |
| #731 | fix(ts): narrow remaining 22 any sites in college.ts + consumer casts | frontend-only fix; property tests need fast-check (not installed) |
| #732 | refactor(types): narrow college-management-context any → Application/CollegeRanking (18 sites) | frontend-only fix; property tests need fast-check (not installed) |
| #733 | fix(ts): narrow final any sites — redistribution_info, RankingData, config types | frontend-only fix; property tests need fast-check (not installed) |
| #753 | fix(preview): ensure PDF Content-Type for inline iframe when type param is a document category | frontend-only fix; property tests need fast-check (not installed) |
| #761 | fix(college): replace non-null assertions with optional chaining in ApplicationReviewPanel | frontend-only fix; property tests need fast-check (not installed) |
| #765 | fix(frontend): use apiClient in EditScheduleDialog to fix auth and URL bugs | frontend-only fix; property tests need fast-check (not installed) |
| #766 | fix(frontend): update semester-selector to read from ApiResponse wrapper | frontend-only fix; property tests need fast-check (not installed) |
| #780 | fix(revoke): set success message after fetchData to prevent race condition | frontend-only fix; property tests need fast-check (not installed) |
| #814 | fix(frontend): version-pin pdf.js worker URL to prevent stale cache | frontend-only fix; property tests need fast-check (not installed) |
| #837 | fix(application): show student postal account to admins | frontend-only fix; property tests need fast-check (not installed) |
| #892 | fix(frontend): guard file preview against createObjectURL on non-Blob restored files | frontend-only fix; property tests need fast-check (not installed) |
| #926 | fix(auth): warn that NYCU Portal SSO session persists after logout (#925) | frontend-only fix; property tests need fast-check (not installed) |
| #943 | fix(preview): allow same-origin iframe framing for /api/v1/preview proxies (#942) | frontend-only fix; property tests need fast-check (not installed) |
| #944 | fix(preview): clear PDF preview skeleton via fallback timer (onLoad unreliable) | frontend-only fix; property tests need fast-check (not installed) |
| #1056 | fix: unify iframe-framable file-preview proxies under /api/v1/preview | frontend-only fix; property tests need fast-check (not installed) |
| #1060 | fix(preview): bound framable-preview matcher to exclude /api/v1/preview-* siblings | frontend-only fix; property tests need fast-check (not installed) |
| #1088 | fix(ui): show MOE sub-types as 教育部 instead of 教育部+N | frontend-only fix; property tests need fast-check (not installed) |
| #1097 | fix(auth): dispatch session-expired on typed-client 401 and skip credential endpoints | frontend-only fix; property tests need fast-check (not installed) |
| #1100 | fix(frontend): clarify student wizard notice and advisor copy | frontend-only fix; property tests need fast-check (not installed) |
| #1101 | fix(frontend): remove empty Contact Information section from footer | frontend-only fix; property tests need fast-check (not installed) |
| #1104 | fix(frontend): FileUpload drops selected files + leaks blob URLs (#1096) | frontend-only fix; property tests need fast-check (not installed) |
| #1120 | fix(frontend): rename admin history tab and config actions column labels | frontend-only fix; property tests need fast-check (not installed) |
| #1122 | fix(frontend): user permission list pagination + role filter | frontend-only fix; property tests need fast-check (not installed) |
| #1124 | fix(ui): update moe_1w scholarship label to 每月 $5000 元 wording | frontend-only fix; property tests need fast-check (not installed) |
| #1152 | fix: wrap roster preview college tabs instead of overflowing the card | frontend-only fix; property tests need fast-check (not installed) |
| #1192 | fix(auth): refresh user from /auth/me so SSO logins get college_code (staging 學院匯出總表 dropdown empty) | frontend-only fix; property tests need fast-check (not installed) |
| #1196 | fix: zoom/download controls for the 閱讀獎學金要點 PDF viewer with a hardened reading gate | frontend-only fix; property tests need fast-check (not installed) |
| #1236 | fix(security): resolve CodeQL alerts #9, #10, #13 | frontend-only fix; property tests need fast-check (not installed) |
| #1266 | fix(student-timeline): 已核定(請洽院辦) 於管理員開放查看分發時亮起 | frontend-only fix; property tests need fast-check (not installed) |
| #1274 | fix(csp): remove unsafe-inline from production style-src (#1273) | frontend-only fix; property tests need fast-check (not installed) |
| #1336 | fix(ui): rename system branding to PhD Scholarship System | frontend-only fix; property tests need fast-check (not installed) |
| #1345 | fix: use Portal app ID 'esas' for production SSO login | frontend-only fix; property tests need fast-check (not installed) |
| #1346 | fix: use Portal app ID 'ssaa' for production SSO login | frontend-only fix; property tests need fast-check (not installed) |
| #1350 | fix: send scholarship config deadlines as UTC instants, not local wall-clock | frontend-only fix; property tests need fast-check (not installed) |
| #1358 | fix: alert students when an uploaded document exceeds the size limit | frontend-only fix; property tests need fast-check (not installed) |
| #1387 | fix(preview): stop fetching just-selected blob: files in the preview dialog | frontend-only fix; property tests need fast-check (not installed) |
| #1394 | fix(ui): keep the 指導教授 notes under the 指導教授資訊 heading | frontend-only fix; property tests need fast-check (not installed) |
| #1416 | fix: 學生申請第 3 步完成度未計入個人資料儲存狀態 | frontend-only fix; property tests need fast-check (not installed) |
| #1436 | fix: Safari blank PDF preview — serve frame-ancestors 'self' (#1434) | frontend-only fix; property tests need fast-check (not installed) |
| #1472 | fix(security): send a CSP for public static assets | frontend-only fix; property tests need fast-check (not installed) |
| #1473 | fix(security): static-asset security headers from Next.js (release ZAP baseline) | frontend-only fix; property tests need fast-check (not installed) |
| #1481 | fix: 學院列表身分別 外籍生誤顯示為陸生 | frontend-only fix; property tests need fast-check (not installed) |
| #1504 | fix: 教授指派下拉選單改為打開時才載入，避免申請管理表格觸發 429 | frontend-only fix; property tests need fast-check (not installed) |
| #1511 | fix: unpin stale Alpine nodejs and clear next/zod audit advisories | frontend-only fix; property tests need fast-check (not installed) |

## No application logic changed (CI / infra / tests / seed / docs) (151)

| PR | Title | Note |
|---|---|---|
| #1 | fix(ssl): downgrade Python to 3.12 to avoid OpenSSL certificate verif… | no application logic changed (CI / infra / tests / seed / docs) |
| #4 | Fix/prodction deploy | no application logic changed (CI / infra / tests / seed / docs) |
| #5 | Security: Fix password exposure in backup script and document privileged container | no application logic changed (CI / infra / tests / seed / docs) |
| #6 | Fix/prodction deploy | no application logic changed (CI / infra / tests / seed / docs) |
| #24 | fix: update staging image owner from jotpalch to anud18 | no application logic changed (CI / infra / tests / seed / docs) |
| #27 | fix: add mock SIS data for all DB students | no application logic changed (CI / infra / tests / seed / docs) |
| #47 | fix: make local dev setup work on a fresh clone | local dev setup |
| #48 | fix(frontend): repair Frontend Tests CI job | no application logic changed (CI / infra / tests / seed / docs) |
| #51 | fix(ci): use repository_owner for ghcr image namespace | no application logic changed (CI / infra / tests / seed / docs) |
| #52 | fix(ci): use repository_owner for ghcr image namespace in main pipeline | no application logic changed (CI / infra / tests / seed / docs) |
| #57 | fix(seed): repair distribution test data seed for roster generation | no application logic changed (CI / infra / tests / seed / docs) |
| #83 | fix: correct stale OCR test assertion for raw_response field (#79) | no application logic changed (CI / infra / tests / seed / docs) |
| #96 | chore(ci): sync generated OpenAPI types — fix API Types Check failure on main | no application logic changed (CI / infra / tests / seed / docs) |
| #101 | ci(claude-review): skip review for dependabot[bot] PRs | no application logic changed (CI / infra / tests / seed / docs) |
| #105 | ci(monitoring): include GH_PAT in pre-flight secret check | no application logic changed (CI / infra / tests / seed / docs) |
| #110 | fix(monitoring): postgres SSL + MinIO scrape + auth=public | no application logic changed (CI / infra / tests / seed / docs) |
| #113 | fix(monitoring): remaining No-data panels (MinIO bucket/node + postgres datname) | no application logic changed (CI / infra / tests / seed / docs) |
| #116 | fix(monitoring): close the last 8 staging No-data panels | no application logic changed (CI / infra / tests / seed / docs) |
| #117 | fix(monitoring): bump dashboard version so reprovision actually fires | no application logic changed (CI / infra / tests / seed / docs) |
| #118 | fix(monitoring): docker restart Grafana after reload | no application logic changed (CI / infra / tests / seed / docs) |
| #120 | fix(monitoring): editable=false on all dashboards (fixes Cannot change resource manager) | no application logic changed (CI / infra / tests / seed / docs) |
| #121 | fix(monitoring): new uid for application-logs to bypass stuck Grafana resource manager | no application logic changed (CI / infra / tests / seed / docs) |
| #122 | fix(monitoring): MinIO S3 panels use the metric names MinIO actually emits | no application logic changed (CI / infra / tests / seed / docs) |
| #123 | fix(monitoring): MinIO S3 API Errors panel - explicit sum, no regex selector | no application logic changed (CI / infra / tests / seed / docs) |
| #125 | fix(monitoring): Loki alert rules need reduce+threshold expressions | no application logic changed (CI / infra / tests / seed / docs) |
| #127 | fix(monitoring): escape webhook payload — fixes 422 from GitHub /dispatches | no application logic changed (CI / infra / tests / seed / docs) |
| #129 | fix(monitoring): remove toString from webhook template | no application logic changed (CI / infra / tests / seed / docs) |
| #130 | fix(monitoring): drop toString | no application logic changed (CI / infra / tests / seed / docs) |
| #133 | fix: minimal webhook payload | no application logic changed (CI / infra / tests / seed / docs) |
| #135 | fix: 10-key payload | no application logic changed (CI / infra / tests / seed / docs) |
| #140 | fix: revert URL + lower repeat | no application logic changed (CI / infra / tests / seed / docs) |
| #146 | ci(monitoring): build webhook-bridge before up | no application logic changed (CI / infra / tests / seed / docs) |
| #148 | fix(monitoring): GH_PAT readable by both Grafana and webhook-bridge | no application logic changed (CI / infra / tests / seed / docs) |
| #153 | fix(monitoring): silence DatasourceNoData + guard humanize + restore 4h repeat_interval | no application logic changed (CI / infra / tests / seed / docs) |
| #156 | fix(monitoring): widen Loki reject_old_samples_max_age to 720h | no application logic changed (CI / infra / tests / seed / docs) |
| #160 | fix(deploy): bump cadvisor pin v0.54.2 → v0.55.1 (tag did not exist) | no application logic changed (CI / infra / tests / seed / docs) |
| #161 | fix(monitoring): bridge collapses envelope into 1 dispatch (revert PR #154 fan-out) | no application logic changed (CI / infra / tests / seed / docs) |
| #168 | fix(monitoring): two PromQL bugs in container alert rules | no application logic changed (CI / infra / tests / seed / docs) |
| #177 | test(ci): Phase 1 follow-ups — fix broken smoke tests + flip gate to required | smoke-test gate |
| #179 | fix(workflows): monitoring-alert label creation + summary apostrophe escaping | no application logic changed (CI / infra / tests / seed / docs) |
| #186 | fix(nightly): pre-create nightly-failure label so issue filing works | no application logic changed (CI / infra / tests / seed / docs) |
| #187 | fix(audit): realign audit-log contract tests with current service signatures | no application logic changed (CI / infra / tests / seed / docs) |
| #188 | fix(docker): backend build COPY references missing emails path | no application logic changed (CI / infra / tests / seed / docs) |
| #189 | fix(tests): tag slow tests so the nightly slow-lane has something to run | no application logic changed (CI / infra / tests / seed / docs) |
| #190 | fix(ci): chown frontend/node_modules before host npm ci in E2E Smoke | no application logic changed (CI / infra / tests / seed / docs) |
| #192 | fix(nightly): apply node_modules chown to E2E Full (same EACCES as ci.yml) | no application logic changed (CI / infra / tests / seed / docs) |
| #193 | fix(nightly): migrate + seed before E2E Full Playwright run | no application logic changed (CI / infra / tests / seed / docs) |
| #194 | fix(e2e): correct review table names + roster spec scholarship choice | no application logic changed (CI / infra / tests / seed / docs) |
| #195 | chore(workflows): opt every workflow into Node.js 24 runtime | no application logic changed (CI / infra / tests / seed / docs) |
| #209 | fix(ci): run alembic migrations + seeds in backend container before E2E Smoke | no application logic changed (CI / infra / tests / seed / docs) |
| #212 | fix(pii): scrub historical std_pid plaintext from audit_logs | no application logic changed (CI / infra / tests / seed / docs) |
| #219 | fix(tests): use lowercase enum member NotificationPriority.urgent | no application logic changed (CI / infra / tests / seed / docs) |
| #223 | fix(monitoring): guard PrometheusStorageLow alert against division-by-zero (#184) | no application logic changed (CI / infra / tests / seed / docs) |
| #285 | fix(frontend-tests): skip 7 admin tests broken by jest.mock infra regression | no application logic changed (CI / infra / tests / seed / docs) |
| #313 | fix(deploy): wire PII_ENCRYPTION_KEYS into staging container env (#284) | no application logic changed (CI / infra / tests / seed / docs) |
| #374 | fix(staging): harden cadvisor against restart loop (closes #152) | no application logic changed (CI / infra / tests / seed / docs) |
| #463 | test(backend): pin RosterNotificationService role-defaults + uncover UserRole.processor bug (#462) | no application logic changed (CI / infra / tests / seed / docs) |
| #485 | fix(tests): clear 5 F821 errors from schema-cleanup dead code | no application logic changed (CI / infra / tests / seed / docs) |
| #486 | fix(test): correct 15-vs-14-digit off-by-one in postal-account test | no application logic changed (CI / infra / tests / seed / docs) |
| #487 | fix(test): exclude DB-coupled reference-data tests from smoke gate | no application logic changed (CI / infra / tests / seed / docs) |
| #488 | fix(test): r-prefix docstring to clear SyntaxWarning on regex pattern | no application logic changed (CI / infra / tests / seed / docs) |
| #491 | fix(tests): skip 22 stale MinIOService unit tests pending #490 rewrite | no application logic changed (CI / infra / tests / seed / docs) |
| #492 | fix(tests): module-skip stale model-comprehensive tests (track in #490) | no application logic changed (CI / infra / tests / seed / docs) |
| #493 | fix(tests): module-skip stale application_service comprehensive tests (#490) | no application logic changed (CI / infra / tests / seed / docs) |
| #494 | test: skip stale test_email_management_service tests (#490 cluster) | no application logic changed (CI / infra / tests / seed / docs) |
| #495 | test(core-utilities): fix 8 schema-drift failures — backend -m unit now fully green | no application logic changed (CI / infra / tests / seed / docs) |
| #496 | test(debug-panel): unskip 3 tests via use-auth mock | no application logic changed (CI / infra / tests / seed / docs) |
| #500 | test(core-security): fix 5 schema-drift failures (29 → 34 passing) | no application logic changed (CI / infra / tests / seed / docs) |
| #515 | chore(tests): delete stale test rot — test_minio_service + test_models_comprehensive (closes #490) | deleted stale tests |
| #623 | SECURITY: override transitive postcss to fix 8.4.31 XSS | no application logic changed (CI / infra / tests / seed / docs) |
| #639 | fix(frontend): merge duplicate experimental blocks in next.config.mjs | no application logic changed (CI / infra / tests / seed / docs) |
| #716 | fix(nightly): delete orphaned test that imports deleted module | no application logic changed (CI / infra / tests / seed / docs) |
| #718 | fix(alembic): handle UNIQUE INDEX vs UNIQUE CONSTRAINT in email_templates migration | no application logic changed (CI / infra / tests / seed / docs) |
| #769 | test(e2e): self-contained admin revoke-dialog spec + fix semester race condition | no application logic changed (CI / infra / tests / seed / docs) |
| #778 | chore(deps): force ws>=8.20.1 to patch uninitialized memory disclosure (Dependabot #111) | no application logic changed (CI / infra / tests / seed / docs) |
| #808 | ci(deploy): add staging auto-rollback on failure + downtime health monitor (#315) | no application logic changed (CI / infra / tests / seed / docs) |
| #812 | fix(nginx): route system-settings upload/file proxy to frontend | no application logic changed (CI / infra / tests / seed / docs) |
| #815 | fix(nginx): serve /pdf.worker.min.mjs via no-slash proxy | no application logic changed (CI / infra / tests / seed / docs) |
| #823 | test(roster): cover _create_roster_item + excel row mapping; pin std_pid fix (#819) | no application logic changed (CI / infra / tests / seed / docs) |
| #848 | fix(tests): update nycu_employee assertions for ApiResponse wrapper | no application logic changed (CI / infra / tests / seed / docs) |
| #851 | fix(tests): use dependency_overrides for OCR endpoint auth (closes #850) | no application logic changed (CI / infra / tests / seed / docs) |
| #861 | fix(tests): repair _sa_instance_state model-construction in pure-helper tests | no application logic changed (CI / infra / tests / seed / docs) |
| #867 | fix(tests): repair pre-existing unit-suite failures (wrong class + stale model API) | no application logic changed (CI / infra / tests / seed / docs) |
| #868 | fix(tests): convert test_scholarship_configuration_service to async | no application logic changed (CI / infra / tests / seed / docs) |
| #872 | fix(tests): force-disable SIS API in StudentService service fixture (last CI unit failure) | no application logic changed (CI / infra / tests / seed / docs) |
| #874 | fix(roster): resilient export dir + nycu test cache isolation (nightly #869) | export dir permissions |
| #875 | fix(e2e): align professor-reject-upsert spec with reject-is-rejected policy (#869) | no application logic changed (CI / infra / tests / seed / docs) |
| #881 | fix(tests): deterministic tamper in pii-crypto test (flaky DID NOT RAISE) | no application logic changed (CI / infra / tests / seed / docs) |
| #883 | fix(e2e): professor cannot re-review a rejected app (403), per policy (#869) | no application logic changed (CI / infra / tests / seed / docs) |
| #891 | fix(staging): set BASE_URL to staging origin (file/email URLs were localhost) — fixes #889 | no application logic changed (CI / infra / tests / seed / docs) |
| #896 | test: fix + wire two orphaned deep test suites into CI | no application logic changed (CI / infra / tests / seed / docs) |
| #904 | test(ci): wire ~64 orphaned async test files into CI + invariant guard | no application logic changed (CI / infra / tests / seed / docs) |
| #930 | fix(frontend): pin pdfjs-dist + regen pdf worker at build — fixes regulations PDF preview (#928) | no application logic changed (CI / infra / tests / seed / docs) |
| #931 | fix(scripts): backfill legacy placeholder bank-account-proof documents (#929) | one-off backfill script |
| #956 | fix(staging-e2e): teardown env bug, MinIO mirror, parametrize new specs, full-roster import | no application logic changed (CI / infra / tests / seed / docs) |
| #957 | fix(staging-e2e): route replica browser traffic through an nginx that mirrors live staging | no application logic changed (CI / infra / tests / seed / docs) |
| #996 | fix(#963): guard destructive migration 06e8a66d9437 against data loss (audit gap G1) | no application logic changed (CI / infra / tests / seed / docs) |
| #1012 | fix(prod): go-live blockers P1/P5/P9/P10 + SUPER_ADMIN env — compose, deploy template, monitoring, nginx, docs | no application logic changed (CI / infra / tests / seed / docs) |
| #1018 | fix(mirror): carry only the executable CI/CD to prod, never the setup-guide docs | no application logic changed (CI / infra / tests / seed / docs) |
| #1021 | fix(ci): clear red lanes — approve-reject spec to G16, drop vestigial Pages workflow, retry staging-e2e health | no application logic changed (CI / infra / tests / seed / docs) |
| #1039 | fix(staging): stop deploy-time OOM (cap monitoring memory) + dedup e2e failure issue | no application logic changed (CI / infra / tests / seed / docs) |
| #1040 | fix(#953): pin claude-code-action to @v1 (direct_prompt → prompt) | no application logic changed (CI / infra / tests / seed / docs) |
| #1044 | fix(staging): wait for backend boot before migrating (stop deploy OOM) | no application logic changed (CI / infra / tests / seed / docs) |
| #1046 | fix(student-api): drop HMAC auth (fix staging deploy crash-loop) | student-API auth config |
| #1055 | fix(nginx): route /api/v1/export-package to frontend Next.js proxy | no application logic changed (CI / infra / tests / seed / docs) |
| #1094 | test(ci): wire 73 orphaned tests into CI lanes, hard-gate E2E Smoke and npm audit | no application logic changed (CI / infra / tests / seed / docs) |
| #1149 | fix: align academies names with core/college_mappings.py | no application logic changed (CI / infra / tests / seed / docs) |
| #1165 | fix: guard migration downgrade when applications table is absent | no application logic changed (CI / infra / tests / seed / docs) |
| #1198 | fix(deps): resolve Dependabot security alerts in backend and frontend | no application logic changed (CI / infra / tests / seed / docs) |
| #1208 | fix(deps): bump next to 15.5.21 to resolve three high-severity advisories | no application logic changed (CI / infra / tests / seed / docs) |
| #1228 | fix(seed): open the phd_114 renewal window so 匯入續領生 works on a fresh DB | no application logic changed (CI / infra / tests / seed / docs) |
| #1230 | ci: fix staging deploy failing on /api/v1/docs 404 smoke test | no application logic changed (CI / infra / tests / seed / docs) |
| #1231 | fix: stop advertising /api/v1/docs from the root endpoint in production | docs link in prod |
| #1235 | fix(deps): resolve Dependabot security alerts across mock API, docs and frontend | no application logic changed (CI / infra / tests / seed / docs) |
| #1237 | fix(production-workflows): repair unrunnable templates; promote upstream images instead of rebuilding | no application logic changed (CI / infra / tests / seed / docs) |
| #1238 | fix(deps): sync backend/pyproject.toml pins to requirements.txt, closing 28 Dependabot alerts | no application logic changed (CI / infra / tests / seed / docs) |
| #1263 | fix(test): 修正續領測試的學年度凍結失效（main integration lane 因跨學年度而失敗） | no application logic changed (CI / infra / tests / seed / docs) |
| #1278 | fix(production): repair the production deploy path — logrotate, monitoring wiring, sudo dependency | no application logic changed (CI / infra / tests / seed / docs) |
| #1282 | fix(production-workflows): add least-privilege GITHUB_TOKEN permissions to templates | no application logic changed (CI / infra / tests / seed / docs) |
| #1283 | fix(security): resolve production Dependabot alerts (stale mirror manifest + vulnerable deps) | no application logic changed (CI / infra / tests / seed / docs) |
| #1286 | fix(security): drop fastapi-mail, bump cryptography to 50.0.0 | dependency swap |
| #1289 | fix(security): resolve Fortify OWASP Top 10 scan findings (naass-1.0.2) | no application logic changed (CI / infra / tests / seed / docs) |
| #1297 | chore: upgrade dependencies for security fixes | no application logic changed (CI / infra / tests / seed / docs) |
| #1305 | ci: add Fortify scan production workflow template (fix GitHub Actions command injection) | no application logic changed (CI / infra / tests / seed / docs) |
| #1310 | fix: resolve AppScan staging findings (hidden dirs, headers, caching) | response headers / hidden dirs |
| #1311 | fix: emit COOP/COEP on static-asset responses for per-URL scanner checks | no application logic changed (CI / infra / tests / seed / docs) |
| #1321 | fix(prod-db): pin network name so the monitoring stack can attach | no application logic changed (CI / infra / tests / seed / docs) |
| #1340 | fix: monitoring deploy works on a production runner without passwordless sudo | no application logic changed (CI / infra / tests / seed / docs) |
| #1344 | fix: default MINIO_SECURE to false in the production compose | no application logic changed (CI / infra / tests / seed / docs) |
| #1363 | fix: 移除國科會子類型的重複說明文字 | no application logic changed (CI / infra / tests / seed / docs) |
| #1364 | fix: 移除國科會子類型的重複說明文字 | no application logic changed (CI / infra / tests / seed / docs) |
| #1365 | fix: 縮短 nstc description migration 的 revision id（修 staging 部署失敗） | no application logic changed (CI / infra / tests / seed / docs) |
| #1383 | fix: production health check misreports a secret-scope gap as an outage | no application logic changed (CI / infra / tests / seed / docs) |
| #1422 | fix: make monitoring alerts actually reach someone | no application logic changed (CI / infra / tests / seed / docs) |
| #1430 | fix: stop monitoring-alert issue creation failing on empty labels | no application logic changed (CI / infra / tests / seed / docs) |
| #1431 | fix: update two stale nightly e2e specs | no application logic changed (CI / infra / tests / seed / docs) |
| #1435 | docs: fix stale facts and conflicts in Claude Code config | no application logic changed (CI / infra / tests / seed / docs) |
| #1451 | fix(deps): clear new bun audit advisories (handlebars, source-map-js, postcss-selector-parser) | no application logic changed (CI / infra / tests / seed / docs) |
| #1459 | fix: allow 50MB application document uploads in production | no application logic changed (CI / infra / tests / seed / docs) |
| #1505 | fix: widen dependabot agent allowed tools | no application logic changed (CI / infra / tests / seed / docs) |
| #1506 | fix: pre-install deps for dependabot agent | no application logic changed (CI / infra / tests / seed / docs) |
| #1507 | fix: bump black to 26.10.1 (Dependabot) | no application logic changed (CI / infra / tests / seed / docs) |
| #1508 | fix: install CJK font in dependabot agent | no application logic changed (CI / infra / tests / seed / docs) |
| #1509 | fix: bump pypdf to 6.21.2 (Dependabot) | no application logic changed (CI / infra / tests / seed / docs) |
| #1512 | fix: wait for nginx PID file before reloading after deploy | no application logic changed (CI / infra / tests / seed / docs) |
| #1522 | fix: double prod nginx API rate limit (40r/s, burst 80) | no application logic changed (CI / infra / tests / seed / docs) |
| #1523 | fix: bump pypdf to 6.21.4 (Dependabot) | no application logic changed (CI / infra / tests / seed / docs) |
| #1525 | fix(security): resolve Fortify 1.2.2 findings (Dockerfile + secrets: inherit) | no application logic changed (CI / infra / tests / seed / docs) |
| #1540 | fix(frontend): bump Alpine nodejs pin to 22.23.5-r0 | no application logic changed (CI / infra / tests / seed / docs) |
| #1562 | fix(pages): sorted 造冊 follows 分發名單 order + 學院 check columns | no application logic changed (CI / infra / tests / seed / docs) |
| #1563 | fix(frontend): bump Alpine nodejs pin to 22.24.0-r0 | no application logic changed (CI / infra / tests / seed / docs) |

