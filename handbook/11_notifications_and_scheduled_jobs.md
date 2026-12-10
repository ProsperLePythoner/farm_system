# 11 — Notifications and Scheduled Jobs

## 1. The problem and the concept

The farm wants emails like "tomatoes in Block A are ready", "order #57 is 7 days
overdue". Requirements: only the **right people** get them, people can **opt
out**, failures **retry**, nobody gets the **same email twice**, and it must run
on **serverless hosting** (no always-on worker).

Concepts used:

* **Scheduler / cron:** something calls an endpoint on a timetable.
* **Outbox pattern:** don't send inside the main flow; write a "to send" row to
  the database, and a separate step sends it and records the result.
* **Idempotent producer:** running the producer twice must not create duplicates.
* **Retry with exponential backoff.**
* **Opt-out stored, not opt-in** (see §4).

## 2. End-to-end flow

```
Vercel Cron  (vercel.json: 0 4 * * *  ─ 04:00 UTC = 07:00 farm time)
   │  GET /dashboard/cron/daily-digest/   Authorization: Bearer <CRON_SECRET>
   ▼
DailyDigestCronView (apps/dashboard/views.py)
   │  constant-time secret check; 403 if missing/wrong; no secret ⇒ always 403
   ▼
run_scheduled_notifications(today)   (apps/notifications/services.py)
   ├─ QUEUE (each category in its own savepoint + try/except)
   │    1. harvest digest         → one email/person/day
   │    2. payment due reminders  → per order, cadence logic
   │    3. sales summary          → daily|weekly|monthly
   │    4. financial activity digest → audit rows since last digest
   ├─ DISPATCH  dispatch_notifications()  (batch ≤ 200, retry-aware)
   └─ PURGE     purge_old_deliveries()  (finished rows > 90 days)
   ▼
JSON result: queued/attempted/sent/failed/skipped/queue_errors/permanently_failed/purged
   HTTP 502 if anything failed or errored (so Vercel marks the run failed), else 200
```

Manual equivalents:

```powershell
python manage.py send_reminders --dry-run            # print what would be sent
python manage.py send_reminders --dry-run --date 2026-11-02   # pretend it is that day
python manage.py send_reminders                       # really run it
```

## 3. Data model (`apps/notifications/models.py`)

### `NotificationDelivery` (the outbox)

| Field | Meaning |
|---|---|
| `event_key` | Unique identity of the *event* ("harvest-digest:2026-12-11") |
| `event_type` | `harvest_digest`, `payment_due_reminder`, `sales_summary`, `audit_digest` (+ legacy per-event types still handled by `_prepare_context`) |
| `recipient` (FK SET_NULL) + `recipient_identifier` | Who; id string retained |
| `recipient_email` | Address at queue/send time |
| `required_permissions` (JSON) | Permissions the person must *still* hold at send time |
| `template_name`, `subject`, `context` (JSON) | What to render |
| `status` | pending → sending → sent / failed / skipped |
| `attempt_count`, `last_attempt_at`, `next_attempt_at`, `sent_at`, `last_error` | Retry bookkeeping |

* **Unique** `(event_key, recipient_identifier)` → idempotent queueing.
* Indexes on `(status, next_attempt_at)` (the dispatcher's query) and
  `(record_type, record_identifier)`.

### `NotificationOptOut`
`(user, category)` unique. Category `all` = pause everything.

## 4. Categories and permissions (`categories.py`)

Single list used by the daily run, the preferences menu and the unsubscribe links.

| Key | Label | Required permissions |
|---|---|---|
| `harvest_window` | Harvest windows | view planting/crop/field/harvest |
| `payment_reminders` | Payment reminders | order perms + `view_payment` |
| `sales_summary` | Sales summary | order, orderitem, customer view |
| `financial_activity` | Financial activity | order perms |

**Why store opt-outs, not opt-ins:** everyone receives every kind they're
permitted to see; a *new* category needs no data migration and no one is
silently excluded.

### Who is eligible (`eligible_recipients`)
Active user, non-blank syntactically valid email, **has all permissions** for the
category, **has not opted out** of the category or `all`. Permission is checked
again at send time (`_attempt_delivery`): if the role changed since queueing
the delivery is **skipped**, not sent.

## 5. The four producers

### a) Harvest digest
`_harvest_context(today)` reuses `dashboard.services.harvest_section()`:
open windows, **imminent** (`soon` within `HARVEST_REMINDER_LEAD_DAYS`) and
missed. If none → nothing queued. `event_key = harvest-digest:<date>`.

### b) Payment due reminders (`_due_reminder_kind`)
For orders with outstanding balance and a due date ≤ today + lead days.
Decision by **what was already sent**, not exact day arithmetic:

| When | Reminder key |
|---|---|
| `lead_days` before (default 3) | `before-3-days` |
| due today | `due-today` |
| overdue, none sent yet | `overdue-N-days` |
| overdue, last reminder ≥ `PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS` ago (default 7) | `overdue-N-days` |

`_sent_reminder_keys()` reads previous `event_key`s
(`due-date:<order>:<due>:<key>`) to learn what's been queued. Consequence: **a
skipped cron day is caught up next run** instead of silently losing a reminder.
Changing an order's due date creates a new key space (the due date is in the key).
At send time `_prepare_context` **re-validates**: if the order no longer has an
outstanding balance or the due date changed, the delivery is **skipped**.

### c) Sales summary
Period from `SALES_SUMMARY_FREQUENCY`: *daily* = yesterday; *weekly* = the
previous Monday–Sunday; *monthly* = previous calendar month. Reuses
`build_sales_report`. Built once per permission level (with/without payments).

### d) Financial activity digest
Audit rows after the **watermark** (`last_audit_id` in the newest
`audit_digest` row's context; first run = last 24 h). One email lists up to 100
entries ("… and N more"). People without `view_payment` only see order events.
`event_key = audit-digest:<last_audit_id>`.

## 6. Dispatch, retry, failure

`dispatch_notifications()`:

1. Validates tunables (must be positive).
2. Recovers stale `sending` rows (older than 90 min → `failed`, retry now).
3. Selects due rows (`pending`/`failed`, `next_attempt_at <= now`, attempts < max),
   oldest first, **max 200** per run.
4. For each: `_attempt_delivery` → atomic claim (see `08`) → pre-send checks
   (active user, still has permissions, valid email, not opted-out) → render
   template → append footer → `EmailMessage.send(fail_silently=False)`.
5. Exception → status `failed`, `last_error` truncated to 1000 chars,
   `next_attempt_at = now + base×2^(attempt−1)` (base 3600 s → 1 h, 2 h, 4 h, 8 h);
   after 5 attempts: `next_attempt_at = None` and a loud `logger.error`.
6. Success → `sent`, `sent_at` set, `last_error` cleared.

Emails are **plain text** (`templates/notifications/emails/*.txt`:
`harvest_digest`, `due_date_reminder`, `sales_summary`, `audit_digest`,
plus legacy `financial_activity.txt` and the include `_audit_value_lines.txt`).

## 7. Preferences and unsubscribe

* **Preferences menu** (navbar "Preferences" → "Email notifications"):
  `static/js/prefs.js` calls `GET/POST /notifications/preferences/`
  (`NotificationPreferencesView`, JSON). GET returns only the categories the user
  is permitted to receive; POST `{category, enabled}` toggles one (validated:
  known category, boolean, permission held, else 400/403). CSRF token comes from
  the hidden input in `prefs_dialog.html` and is sent as `X-CSRFToken`.
* **Footer in every email** explains why it was sent. If `SITE_URL` is set it
  adds a **one-click unsubscribe URL**: a Django **signed token**
  (`signing.dumps({"u": user_id, "c": category}, salt="notification-unsubscribe")`).
  Tokens cannot be forged without `SECRET_KEY` (rotating the secret invalidates
  old links).
* **The link is safe from mail scanners:** a GET only shows a confirmation page;
  the opt-out happens on **POST** (button). Scanners that "click" links don't
  unsubscribe anyone. `@login_not_required` marks the view as public (⚠️ inert
  today; see `16`).

## 8. Retention and privacy

Delivery rows contain customer names and amounts in `context`. After
`NOTIFICATION_RETENTION_DAYS` (90) finished rows (sent, skipped, or permanently
failed) are purged. Never purged: pending/retrying rows and the newest
`audit_digest` (the watermark).

## 9. Email configuration

* Without `EMAIL_HOST` → **console backend** (prints emails in the terminal).
* With it → SMTP (Gmail with a dedicated account + App Password documented in
  `docs/maintenance/gmail_smtp_and_vercel_email_configuration.md`).
* `EMAIL_TIMEOUT = 8` s so a slow SMTP server cannot hang the cron function.
* Gmail uses the authenticated account as the real sender; keep
  `DEFAULT_FROM_EMAIL` on the same address. Gmail daily limits (~500 recipients).
* **Environment changes need a redeploy** on Vercel to take effect.

## 10. Operating and debugging

| Symptom | Look at |
|---|---|
| No emails arrive | cron 200/403/502 in Vercel; `CRON_SECRET` set?; `EMAIL_HOST` set?; user has email + permissions + not opted out; `python manage.py send_reminders --dry-run` |
| Cron shows failed (502) | Response JSON: `queue_errors`, `failed`, `permanently_failed`; Vercel function logs |
| Cron 404 | `vercel.json` path must equal the URL **with trailing slash** |
| Duplicates | very rare crash-between-send-and-save; or two env with same DB |
| Rows stuck | `status=sending` older than 90 min self-heal on next run |
| Inspect queue | `NotificationDelivery` table (⚠️ audit notes asked for a read-only admin; check `apps/notifications/admin.py`) |

## 11. Adding a new notification category

1. Add a `Category(...)` to `CATEGORIES` and an event-type mapping in
   `CATEGORY_BY_EVENT_TYPE` (`categories.py`).
2. Write a `_queue_<thing>(today)` function using `_create_delivery` with a
   deterministic `event_key`.
3. Add a template under `templates/notifications/emails/`.
4. Add the producer to `QUEUE_CATEGORIES`; add a preview in
   `preview_scheduled_notifications`.
5. Handle any special re-validation in `_prepare_context`.
6. Tests: see `test_preferences_and_reminders.py`, `test_env_and_isolation.py`.
No migration needed (opt-outs are free-form strings, max 32 chars).

## 12. Legacy shim

`apps/dashboard/reminders.py` forwards to the notifications service
(`build_digests`, `send_daily_digests`) for older callers and contains an unused
helper (`_recipients`). Safe to delete after confirming nothing imports it.
