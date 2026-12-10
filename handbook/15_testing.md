# 15 — Testing

> ⚠️ Scope note: I read `config/tests.py` fully. The other test files are
> described from their **names**, the project's existing docs
> (`CODEBASE_GUIDE.md`, the Dec 9 migration record) and the code they target.
> Open the files before relying on exact details.

## 1. Concepts

* **Automated tests** are code that exercises your code and fails loudly when
  behaviour changes. They are what let you modify a 15-file money workflow
  years later without fear.
* **Unit test:** one small function/rule (e.g. `round_tsh`).
* **Integration / view test:** simulate an HTTP request through URLs, middleware,
  views, forms, DB and templates (Django's test `Client`).
* **Test database:** Django creates a *separate empty* database (prefix
  `test_`) for each run and destroys it afterwards; production/dev data is never
  touched. Each `TestCase` test runs inside a transaction that is rolled back.

## 2. Running tests

```powershell
python manage.py test                       # everything
python manage.py test apps.sales            # one app
python manage.py test apps.sales.test_stock # one module
python manage.py test apps.sales.tests.SomeClass.test_name
python manage.py test --parallel            # faster (needs DB permission to create test DBs)
python manage.py check                      # configuration sanity (not a test run)
```

PostgreSQL must be reachable with a user allowed to **create databases**. On
**2026-12-09** the full suite was recorded as **284 tests passing**. Always run
the full suite before a production release.

## 3. Where the tests are

| File | Focus (by name / docs) |
|---|---|
| `config/tests.py` | Error pages 400/403/403-CSRF/404/500, anonymous redirect, invalid-form re-render, root redirect |
| `apps/accounts/tests.py` | login/logout, role setup, permission boundaries, user-management safeguards, profile/navbar |
| `apps/accounts/test_role_access_migration.py` | The `0001_sync_sales_role_access` data migration |
| `apps/crops/tests.py` | catalogue CRUD, planting relationships, protected deletes |
| `apps/crops/test_planting_rules.py` | lifecycle rules (complete/abandon guards, constraints) |
| `apps/crops/test_outcomes_and_names.py` | harvest outcomes; case-insensitive/normalised names |
| `apps/harvests/tests.py` | validation, windows, record/edit/delete, lifecycle |
| `apps/customers/tests.py` | contact CRUD, history, delete protection (+ duplicate rules) |
| `apps/sales/tests.py` | order forms/formsets, totals, legacy items, deletes, payments, reports, exports, audit |
| `apps/sales/test_money.py` | TSh rounding / minimum rules |
| `apps/sales/test_stock.py` | overselling prevention |
| `apps/sales/test_order_edit_guard.py` | edit can't lower total below paid |
| `apps/sales/test_audit_story.py` | audit "story" text/formatting incl. odd/legacy data |
| `apps/sales/test_empty_and_ranges.py` | empty states; date-range limits |
| `apps/dashboard/tests.py`, `test_attention.py` | dashboard rendering, permissions sections, attention counts |
| `apps/notifications/tests.py` | delivery/queueing |
| `apps/notifications/test_env_and_isolation.py` | env parsing quirks; one category failing doesn't stop the rest |
| `apps/notifications/test_preferences_and_reminders.py` | opt-outs, reminder cadence |
| `apps/testing/tests.py` | demo routes require login |

## 4. Patterns you'll see (copy them)

From `config/tests.py`:

* `TestCase` with `setUpTestData` (`@classmethod`) to build shared fixtures **once**.
* `self.client.force_login(user)` — skip the login form.
* `Client(enforce_csrf_checks=True)` — CSRF is normally disabled in tests; turn it
  on to test it.
* `@override_settings(DEBUG=False)` — error pages only render when DEBUG is off.
* `assertTemplateUsed`, `assertContains(response, text, status_code=…)`,
  `assertNotContains` (e.g. prove a 500 page doesn't leak
  `"private diagnostic detail"`), `assertRedirects`.
* `self.subTest(url=url)` inside loops → each failure is reported separately.
* A temporary URLconf module injected via `sys.modules` + `override_settings(
  ROOT_URLCONF=…)` to create a route that raises on purpose (test the 500 page
  without adding a real broken route).
* `Client(raise_request_exception=False)` so a view exception becomes a 500
  response instead of a re-raised exception.

## 5. What to test when you change something

| Change | Tests to add/run |
|---|---|
| New permission/role | accounts tests + a view test per role (200 vs 403) |
| New form rule | valid, invalid (message shown), boundary values |
| Money/stock/balance | success path, rule violation, **second-request-sees-first** logic |
| New migration with constraint | data that violates it; migration test if `RunPython` |
| Notification | queue idempotency (run twice → one row), opt-out, permission lost, retry/backoff |
| Template permission checks | render as a role lacking the permission; ensure nothing leaks |
| Date logic | pass `today` explicitly (many functions accept it) instead of relying on the clock |

## 6. Testing notes specific to this project

* **Time:** many services take `today=` (e.g. `harvest_section(today)`,
  `run_scheduled_notifications(today)`, `reporting_period(..., today)`), so
  tests can pin dates deterministically.
* **Email:** Django's test runner swaps in the in-memory email backend; use
  `django.core.mail.outbox`.
* **Settings tweaks:** use `override_settings` for notification tunables.
* A notification test must **isolate** schedulers it isn't about (the Dec 9 fix:
  summary tests were made independent of due-date reminders).
* The Payment Register's *long-history search* is protected by a dedicated test
  (intentional product decision).

## 7. Gaps worth knowing about

* No browser/JS tests (dashboard polling, preferences, drawer are manual).
* No load/concurrency tests: the lock logic is tested logically, not with real
  parallel transactions.
* No CI configuration is visible in the repo (tests are run manually before
  release); consider a GitHub Action running `manage.py test` on push.
