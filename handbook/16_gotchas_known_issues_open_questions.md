# 16 — Gotchas, Known Issues, and Open Questions

Honest list of traps, leftovers and unverified items as of **11 December 2026**.
Severity: 🔴 act on it, 🟡 know about it, ⚪ cosmetic.

## 1. Things that will confuse you

| # | Item | Detail |
|---|---|---|
| 🟡 | **Older docs have drifted** | `docs/architecture/CODEBASE_GUIDE.md` still says `TIME_ZONE="UTC"`, `conn_max_age=0`, "no stock check", "no notifications app". The code now: Dar es Salaam time, `conn_max_age` 60, enforced stock, a full notifications app. `README.md` links to `docs/architecture.md`, `docs/business_rules.md`, `docs/roadmap.md`, etc. at paths that **don't exist** (they live under `docs/architecture/`, `docs/planning/`, `docs/maintenance/`); `docs/architecture/architecture_decisions.md` is **empty**; the guide references a `DOCS_NOTES.md` not in the tree. **Trust code → this handbook → older docs.** |
| 🟡 | Stale comment in `settings.py` | Says connection lifetime is "set to zero"; actual default is 60 (`DB_CONN_MAX_AGE`) |
| 🟡 | `farm_system_codebase_audit_findings.md` is a **snapshot** | Many of its 30 findings are now fixed (§3). Don't re-fix them |
| ⚪ | Tailwind leftovers | `django-tailwind`, `pytailwindcss`, etc. in `requirements.txt`; not used |
| ⚪ | `apps/crops/crops_ui.txt` | Text sketch of a UI; not code |
| ⚪ | `dashboard/reminders.py` | Compatibility shim + unused `_recipients()` |
| ⚪ | `Payment.payment_due` | Placeholder property returning `None` |
| ⚪ | Two audit formatters | `audit_story.py` and `audit_presentation.py` overlap |
| ⚪ | Legacy email event types | `_prepare_context` still handles `order_created`, `payment_deleted`, … and `financial_activity.txt` exists, but current queueing only creates the four digest types |
| 🟡 | Pagination variable name | `base/pagination.html` expects `querystring`; list views provide `pagination_query` — each list template must map one to the other. Check when editing lists |
| 🟡 | `login_not_required` is inert | `notifications.views.unsubscribe` uses `@login_not_required` (Django 5.1+), which only matters if `LoginRequiredMiddleware` is enabled. It isn't, so each view enforces login itself. The decorator is harmless future-proofing; if you ever enable the middleware, mark the **cron** view public too |
| 🟡 | Role display | The navbar shows the *first alphabetical* recognised role; users should have exactly one |
| 🟡 | Admin ≠ app | Django admin bypasses overpayment/stock/audit/notification logic |

## 2. Security & hardening gaps (verify, then decide)

| # | Gap | Notes |
|---|---|---|
| 🔴 | **No password change/reset flow** | `accounts/urls.py` has none. Users can't change their own password; admins set initial passwords. Add Django's `PasswordChangeView` at minimum |
| 🔴 | **No login throttling** (app or `/admin/`) | Consider `django-axes` (DB-backed, serverless-friendly) |
| 🔴 | **No `SECURE_*` / secure-cookie settings** | Behind Vercel's proxy set `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO","https")`, then consider `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, HSTS, SSL redirect. Run `python manage.py check --deploy` |
| 🟡 | `/testing/` routed in production | Demo views (`say_hello`, `get_name`, `testing`) behind login; `get_name` redirects to a relative URL that looks buggy (`"testing/<name>/"`). Remove the app + URL when convenient (needs a migration check: `testing` has its own migrations) |
| 🟡 | Email addresses unverified | Users may enter any email (uniqueness enforced, ownership not) |
| 🟡 | Plain-text email escaping | Audit item #7: ⚠️ not verified — confirm that `{% autoescape off %}` is used in `emails/*.txt` (a customer "Mama's" must not appear as `Mama&#x27;s`). I did not open those templates |
| 🟡 | Audit immutability is app-level | Bulk updates, admin shell and DB access can alter rows |
| 🟡 | Session/cookie hardening | Defaults only |

## 3. Status of the original audit findings (from code read, Dec 2026)

| # | Finding | Status in code |
|---|---|---|
| 1 | Fractions of a cent in totals | ✅ whole-shilling rounding (`money.py`, DB `Round`) |
| 2 | Edit total below paid | ✅ `OrderTotalBelowPaid` |
| 3 | Overselling harvests | ✅ `stock.py`, locks, harvest-edit guard |
| 4 | Stale audit total | ✅ snapshot re-reads items |
| 5 | Planting edits corrupt history | ✅ maturity validators, crop disabled, date check |
| 6 | Env whitespace | ✅ `env_*` helpers; per-category isolation |
| 8 | Emails during request | ✅ now queued + sent by cron (no per-request emails seen) |
| 9 | Missed cron day | ✅ catch-up via already-sent keys |
| 10 | Digest ignores completion | ✅ `harvest_complete=False, abandoned=False` |
| 11 | Notification visibility/retention | ◑ purge exists; check `notifications/admin.py` |
| 12 | Email uniqueness/opt-out | ✅ unique emails, opt-outs, unsubscribe; ⚠️ addresses still unverified |
| 15 | Unpaid orders hidden by default period | ⚠️ unchecked; period defaults still "this month" |
| 16 | Empty state never shown | ✅ `filters_active = Order.objects.exists()` |
| 17 | Negative "opens in" days | ✅ handled in `FieldBoardView` |
| 18 | Unbounded custom ranges | ✅ 5-year cap (not on Payment Register by design) |
| 20 | Complete without harvests | ✅ blocked; `abandoned` added |
| 22 | Case-sensitive uniqueness | ✅ `Lower()` constraints (crops/fields); customers get duplicate check |
| 14 | Date sanity (due < order, payment < order) | ⚠️ unverified; payments already can't be in the future |
| 19 | Unlinking harvest from existing item | ⚠️ unverified |
| 21 | Max validators | ◑ maturity capped; quantity/price/size maxima unverified |
| 23–27 | Security/ops items | ❌ still open (see §2) |
| 29 | Neon kept awake by polling | 🟡 still true (60 s default) |
| 30 | `Planting.status` queries per row | 🟡 prefetch `harvests` where lists show status (done in lists/timeline) |
| 13 | Empty weekly summaries | ⚠️ unverified |

## 4. Design trade-offs you accepted (so you don't "fix" them by accident)

* **Stock is derived**, not a ledger: no returns/waste/adjustments model. If the
  farm needs them, design stock movements first (`roadmap.md` says so).
* **Planting quantity unit is free text** → no "harvest ≤ planted" cap.
* **Order items have no revision history**; "as of" reports use current line
  totals (the audit log holds the history instead).
* **Settings stored per browser** (theme/list layout), not per account.
* **No background worker**; everything async is cron + outbox.
* **CSV exports are synchronous**.
* **"Missed" ≠ failed**: wording is "ended, nothing recorded".
* **Payment Register has no 5-year cap** — intentional.
* **Role = exactly one group per user.**

## 5. Performance/cost notes

* Dashboard polling hits the DB every `DASHBOARD_REFRESH_SECONDS` per open tab.
* Many list pages use annotated subqueries — keep new code on `with_totals()`
  rather than looping in Python.
* `Planting.status` and `HarvestListView` may issue per-row queries if you forget
  `prefetch_related("harvests")`.
* Cold starts + remote DB: every extra query matters.

## 6. Unverified items (I could not confirm from the code I read)

1. How Vercel serves `/static/` (`14` §9).
2. Whether the plain-text email templates disable autoescaping.
3. The behaviour of `password-toggle.js` and `sales-report-period.js` (names only).
4. Contents of per-page templates other than the base shell, dashboard and order form.
5. Exact test counts today (284 on 2026-12-09).
6. What `apps/testing/models.py` contains now.
7. Whether `apps/notifications/admin.py` provides the read-only delivery view the audit asked for.
8. Whether `LoginRequiredMiddleware`-style protection is applied by hosting config (it isn't in `settings.py`).

## 7. Suggested clean-up backlog (small → large)

1. Update `settings.py` DB comment; delete `dashboard/reminders.py::_recipients`.
2. Remove Tailwind leftovers from `requirements.txt` (run tests).
3. Fix/replace broken README doc links; fill or delete `architecture_decisions.md`.
4. Add password change view; run `check --deploy`; add security settings.
5. Remove `testing` app (+ URL) after confirming no migration dependency.
6. Merge `audit_story` / `audit_presentation` helpers.
7. Add CI to run tests on push.
8. Consider login throttling.
9. Optionally: stock-movement model, seasons, calendar (roadmap/observations).
