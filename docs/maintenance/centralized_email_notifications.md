# Centralized Email Notifications

The application sends sales activity notifications after the financial
transaction commits, and uses the existing daily Vercel Cron endpoint for due
date reminders, harvest briefings, sales summaries, and retrying failed
deliveries. Delivery state is stored in `NotificationDelivery`; email sending
is centralized in `apps.notifications.services`.

## Notification types

- **Sales activity:** order creation, meaningful order edits, order deletion,
  payment creation, payment edits, and payment deletion. Order edits are based
  on the fields already captured by the financial audit service.
- **Payment due reminders:** one configurable pre-due reminder, a due-date
  reminder, then recurring overdue reminders at a configurable day interval.
- **Periodic sales summaries:** daily, weekly, or monthly summaries for the
  last complete reporting period.
- **Harvest briefing:** existing harvest-window alerts, now delivered through
  the same persistent service.

An unpaid order with no due date does not receive a payment reminder. Fully
paid orders are excluded. Partial payments remain eligible and the current
outstanding balance is refreshed immediately before a reminder is sent.
Pending reminders are also checked against the order's current due date; a
changed due date invalidates the old schedule.

Sales summaries reuse `build_sales_report`. Sales use order dates, collections
use payment dates, and outstanding/overdue balances are reported as of the
period end. Weekly summaries cover the previous complete Monday-Sunday week
and reuse that period key on daily scheduler runs until the week advances.
Monthly summaries similarly cover the previous complete month. Daily summaries
cover the previous calendar day.

## Recipient and permission rules

Recipient selection uses Django permissions, not hard-coded group names.

- **Order activity and sales totals:** active users with a valid email address
  and `sales.view_order`, `sales.view_orderitem`, and
  `customers.view_customer`.
- **Payment activity, due reminders, collections, and receivables:** the order
  permissions above plus `sales.view_payment`.
- **Harvest briefings:** active users with a valid email address and
  `crops.view_planting`, `crops.view_crop`, `crops.view_field`, and
  `harvests.view_harvest`.

The recipient's active status, current email, and required permissions are
checked again before every delivery attempt. A notification is skipped if the
user is no longer authorized. Payment amounts and balances are not included
for users without `sales.view_payment`.

## Email configuration

Configure these values in the environment; never commit credentials:

| Variable | Purpose | Default |
|---|---|---|
| `EMAIL_BACKEND` | Django email backend/provider import path | SMTP when `EMAIL_HOST` is set; otherwise console |
| `EMAIL_HOST` | SMTP server | Empty |
| `EMAIL_PORT` | SMTP port | `587` |
| `EMAIL_HOST_USER` | SMTP/provider username | Empty |
| `EMAIL_HOST_PASSWORD` | SMTP/provider credential | Empty |
| `EMAIL_USE_TLS` | Enable SMTP STARTTLS | `true` |
| `EMAIL_USE_SSL` | Enable implicit SMTP TLS | `false` |
| `EMAIL_TIMEOUT` | Connection timeout in seconds | `8` |
| `DEFAULT_FROM_EMAIL` | Sender shown to recipients | `Farm System <no-reply@localhost>` |
| `DJANGO_SITE_URL` | Optional public base URL for links | Empty |

When using SMTP, set the host, credentials, sender, and the provider-appropriate
TLS mode. Do not enable both `EMAIL_USE_TLS` and `EMAIL_USE_SSL`. An explicitly
configured Django backend can be used instead of SMTP. Without an email
provider configuration, Django's console backend is selected; this does not
send production email.

## Reminder and summary configuration

| Variable | Purpose | Default |
|---|---|---|
| `HARVEST_REMINDER_LEAD_DAYS` | Advance notice window for harvest briefings | `3` |
| `PAYMENT_DUE_REMINDER_LEAD_DAYS` | Days before a due date for the advance reminder; `0` disables the advance reminder | `3` |
| `PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS` | Repeat interval after the due date | `7` |
| `SALES_SUMMARY_FREQUENCY` | `daily`, `weekly`, or `monthly` | `weekly` |
| `NOTIFICATION_MAX_ATTEMPTS` | Maximum attempts for one delivery | `5` |
| `NOTIFICATION_RETRY_BASE_SECONDS` | First retry delay; later delays grow exponentially | `3600` |
| `NOTIFICATION_STALE_ATTEMPT_MINUTES` | Time before an interrupted `sending` attempt is recovered | `90` |
| `NOTIFICATION_DELIVERY_BATCH_SIZE` | Maximum queued attempts per dispatcher run | `200` |
| `DJANGO_TIME_ZONE` | Local calendar used by date-based schedules | `Africa/Dar_es_Salaam` |

Invalid summary frequencies and non-positive retry, interval, or batch
settings fail explicitly rather than silently disabling delivery.

## Vercel scheduling and deployment requirements

`vercel.json` already schedules
`/dashboard/cron/daily-digest/` at `04:00 UTC` daily. That route now runs all
scheduled notification categories and retryable deliveries. No persistent
worker is required.

According to [Vercel's Cron usage and pricing documentation](https://vercel.com/docs/schedules/cron-jobs/usage-and-pricing),
Hobby cron jobs run at most once per day and may be
invoked up to 59 minutes after their scheduled minute. This is sufficient for
date-based reminders and daily polling for weekly/monthly summaries, but it
does not provide precise-time delivery or sub-daily retry attempts. Upgrade
the Vercel plan or use an external scheduler if those guarantees are needed.
Vercel plan and production environment settings are managed outside this
repository and must be verified in the Vercel project.

Set a long random `CRON_SECRET` in the Vercel Production environment. Vercel
Cron supplies it as `Authorization: Bearer <CRON_SECRET>`; the endpoint
compares it in constant time and rejects requests if it is unset or incorrect.
The current local environment does not contain this secret, so scheduled
endpoint calls are intentionally denied locally unless a local test secret is
configured. Configure `CRON_SECRET` and email provider variables in Vercel,
then redeploy.

Apply database migrations before enabling notification traffic:

```powershell
python manage.py migrate
```

The management command uses the same service as Vercel Cron:

```powershell
python manage.py send_reminders --dry-run
python manage.py send_reminders --date 2026-12-07
```

The first command previews without sending. The second runs the schedule and
can send real emails, so verify the selected email backend before using it.

## Tracking, retries, and operational limits

Each intended recipient and notification event has a unique idempotency key.
The database prevents duplicate queue rows when the cron runs repeatedly.
Delivery records retain the recipient identifier, business record, event,
attempt count and timestamps, status, and last error. Failed attempts are not
marked as sent. Retries use exponential backoff, capped at seven days, up to
`NOTIFICATION_MAX_ATTEMPTS`; the daily cron retries when `next_attempt_at` is
due. The management command can also run the dispatcher manually.

If a process stops while a message is `sending`, a later run marks the stale
attempt failed and retries it. SMTP does not provide a portable idempotency
key, so a rare process failure after provider acceptance but before the sent
status is committed can result in a duplicate email. Normal repeated cron
invocations and reminder schedule changes are deduplicated.

An email transport or template failure is logged and recorded against its
delivery; it does not roll back an order or payment. Queue creation failures
are logged while the audit record remains intact. Configure migrations before
deploying this code and monitor Vercel Cron logs and failed delivery records.
The cron response includes attempt, sent, failed, and skipped counts without
exposing recipient addresses.

## Tests

Use Django's in-memory email backend and the focused suites:

```powershell
python manage.py test apps.notifications.tests apps.dashboard.tests
python manage.py test apps.sales.tests
```

The notification tests cover permission filtering, event types, due-date
changes, partial/full payments, idempotency, retries, rollback behavior,
summary periods, payment-data privacy, and cron authentication. No real email
is sent by the test suite.
