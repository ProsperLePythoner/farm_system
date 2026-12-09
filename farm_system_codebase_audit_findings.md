# Farm System — Codebase Audit Findings

## Audit Scope and Methodology

I read the code in all eight apps, the notification service, the email templates, `settings.py`, the cron view, and the admin files.

- No code was changed during this review.
- Nothing was executed, so tests were not run.
- Production data was not modified.
- Each finding is marked as either:
  - **Confirmed:** Directly visible in the code.
  - **Verify:** Very likely, but should be confirmed with a test.

Three Tier 1 findings come from tracing code paths and should be proven with the tests listed at the end.

---

# Tier 1: Money and Data Integrity

## 1. Order totals can have fractions of a cent

**Status:** Confirmed

### Problem

`quantity` and `unit_price` each have two decimal places, meaning a line total can have four decimal places.

For example:

```python
3.33 * 1.11 = 3.6963
```

This displays as `3.70`.

Payments, however, have two decimal places and may not exceed the outstanding balance.

A customer could pay `3.69`, leaving `0.0063` outstanding indefinitely.

Consequences:

- The order remains partially paid.
- Payment reminders continue indefinitely.
- The same unrounded sum feeds `Order.with_totals`, `reports.py`, and the dashboard.
- CSV exports may display unnecessarily long decimal values.

### Recommended fix

Round each line total to cents in one centralized location.

```python
CENT = Decimal("0.01")

@property
def line_total(self):
    return (self.quantity * self.unit_price).quantize(
        CENT,
        rounding=ROUND_HALF_UP
    )
```

On the database side, use:

```python
Round(F("quantity") * F("unit_price"), 2)
```

Apply this in:

- `models.py`
- `reports.py`
- `dashboard/services.py`

**Before implementation:** Check whether production already contains affected records using the read-only query under [Data Checks](#data-checks-to-run-first).

---

## 2. Editing an order can push its total below what has already been paid

**Status:** Confirmed

### Problem

`OrderUpdateView` allows users to lower prices, quantities, or remove items from orders that already have payments.

This can result in:

- A negative outstanding balance.
- The order status becoming `paid`.
- Payment reminders stopping.
- Audit records and emails reporting the change without preventing it.

### Recommended fix

After saving the items, inside the existing row lock:

1. Reload the order totals.
2. Check whether `annotated_balance < 0`.
3. If negative, roll back the transaction.
4. Display an error message.

Suggested message:

> New total is below the TSh X already paid. Edit or delete the payments first.

---

## 3. Nothing prevents overselling a harvest

**Status:** Confirmed

### Problem

`OrderItemForm` offers every harvest without checking whether the requested quantity exceeds `quantity_harvested`.

Consequently, the same harvest can be sold across unlimited orders.

Additionally, `HarvestUpdateView` allows users to reduce a harvest's quantity below what has already been sold.

### Recommended fix

- Lock harvest rows using `select_for_update`.
- Validate that the summed order-item quantity does not exceed the available harvest quantity.
- Display the remaining quantity in the harvest dropdown.
- Prevent harvest edits that reduce the quantity below the amount already sold.

**Important distinction:** Your existing notes defer a planting-versus-harvest cap. That is a different business rule from sales-versus-stock validation.

---

## 4. The audit "new total" may be stale after an order update

**Status:** Verify

### Problem

`OrderUpdateView` prefetches items. After the formset saves, `order.total_amount` inside `order_audit_snapshot` may still read the pre-edit cache.

This could result in:

- Item rows containing updated values.
- The audit total containing the old value.
- An inconsistent audit snapshot.

### Recommended fix

Build the items list first and calculate the total from it.

```python
items = list(
    order.items.select_related("crop").order_by("pk")
)

total = sum(
    (i.line_total for i in items),
    Decimal("0.00")
)
```

---

## 5. Editing a planting can quietly corrupt historical data

**Status:** Confirmed

### Problem

Changing a planting's crop after harvests or sales exist leaves `OrderItem.crop` pointing to the old crop.

`OrderItem.clean()` then rejects subsequent edits to that order.

Other issues:

- Changing `planting_date` to a date after an existing harvest date is not checked.
- `Crop.maturity_days` has no maximum.
- An extremely large value, such as `9999999`, can cause `planting_date + timedelta(...)` to overflow.

This can break:

- Crop Timeline
- Dashboard
- Harvest list
- Daily digest

### Recommended fixes

1. Add validators to `maturity_days`:

```python
MinValueValidator(1)
MaxValueValidator(3650)
```

2. Disable the crop field in `PlantingForm` once harvests exist.
3. Validate that:

```python
planting_date <= earliest_harvest_date
```

---

# Tier 2: Notifications and Deployment Robustness

## 6. Stray whitespace in environment variables can silently break production

**Status:** Confirmed

### Problem

Copied environment variable values sometimes contain trailing spaces or newlines.

Examples:

- `EMAIL_USE_TLS="true\n"` becomes `False` because the value is lowercased but never stripped.
- `SALES_SUMMARY_FREQUENCY="weekly "` raises `ValueError`.
- Because queueing happens inside one transaction, the entire daily run can fail, preventing harvest digests and due reminders from being queued.
- `CRON_SECRET` is never stripped.
- A blank integer environment variable can crash the site during import.

### Recommended fix

Introduce three small helpers in `settings.py`:

```python
def env_str(n, d=""):
    return os.environ.get(n, d).strip()


def env_bool(n, d=False):
    return env_str(n, str(d)).lower() in {
        "1", "true", "yes", "on"
    }


def env_int(n, d):
    v = env_str(n)
    return int(v) if v else d
```

Use them consistently.

Additionally, isolate each notification category:

- Harvest notifications
- Due-date notifications
- Sales-summary notifications

Give each its own `try/except` and result so one failure does not cancel the others.

---

## 7. Plain-text emails may be HTML-escaped

**Status:** Verify

### Problem

Nothing in the `.txt` email templates or the `_audit_value_lines.txt` include disables autoescaping.

For example, a customer named `Mama's Kitchen` might appear as:

```text
Mama&#x27;s Kitchen
```

### Recommended fix

Wrap each plain-text email template in:

```django
{% autoescape off %}

...

{% endautoescape %}
```

Add a test using a customer named:

```text
Mama's & Sons
```

---

## 8. Emails are sent during the user's request, with one SMTP connection per email

**Status:** Confirmed

### Problem

Saving a payment waits for every recipient.

With one login and up to eight seconds per recipient, this could cause a 5–15 second delay on the sales page.

Additionally, Gmail's daily sending limit is roughly 500 recipients.

For example:

```text
10 recipients × 50 audit events = 500 recipients
```

### Recommended fixes

Possible approaches:

**Option A: Reuse one SMTP connection**

```python
connection = get_connection()
connection.open()

# Reuse connection for messages.
message.connection = connection
```

**Option B: Move audit emails to the daily cron**

This is simpler operationally.

**Option C: Combine daily audit events**

Send one digest per recipient instead of individual emails.

Additional considerations:

- Set `maxDuration` for the cron route.
- Consider lowering `NOTIFICATION_DELIVERY_BATCH_SIZE` to approximately 50.

---

## 9. A missed cron day means a missed reminder

**Status:** Confirmed

### Problem

`_due_reminder_kind` fires only on exact days:

- Due today.
- N days before the due date.
- Multiples of the overdue interval.

Hobby cron jobs can be skipped or delayed.

### Recommended fix

For overdue orders, send a reminder when no overdue reminder has been sent within the last N days, rather than relying on exact multiples.

---

## 10. Email digests ignore planting completion

**Status:** Confirmed

### Problem

`harvest_section` does not include:

```python
.filter(harvest_complete=False)
```

Consequently:

- Fully harvested plantings can continue appearing as "window open".
- Completed plantings without harvest records can appear as "ended with nothing recorded" for 30 days.

### Recommended fix

Add:

```python
.filter(harvest_complete=False)
```

Apply the same logic to the harvest list's upcoming panel.

---

## 11. Notification failures are invisible, and records accumulate

### Problems

1. There is no `admin.py` in the notifications app.
2. Failed or stuck deliveries (`failed`, `attempt_count = 5`) are difficult to identify without reading logs.
3. Context JSON retains customer names and amounts indefinitely.
4. If a function times out between a successful email send and its status update, stale recovery can resend the email.

The last issue means duplicate emails are possible, although rare.

### Recommended fixes

- Register a read-only admin interface for notification deliveries.
- Log or email a superuser when delivery permanently fails.
- Purge deliveries older than approximately 90 days.
- Recognize that duplicate delivery remains possible unless a stronger idempotency mechanism is introduced.

---

## 12. Recipient email addresses are unverified and cannot be opted out of

### Problems

- Users can enter any email address in their profiles.
- Payment emails are sent to those addresses.
- Two users can share the same email address.
- There is no unsubscribe mechanism.
- The person making a change also receives the notification about that change.

### Recommended fixes

1. Enforce case-insensitive email uniqueness.
2. Verify email changes using a link, or at least confirm addresses during account creation.
3. Introduce per-user notification preferences, such as an "Email me about..." setting.
4. Consider excluding the actor from notifications.

---

## 13. Weekly summaries send everyone "0 orders" during empty weeks

### Problem

Users receive weekly summaries even when there are no orders or payments.

### Recommended fix

Skip the summary when there are no orders or payments to report.

---

# Tier 3: Validation and UI Edge Cases

## 14. Date validation issues

The following date combinations are currently allowed:

- `payment_due_date < order_date`.
- A payment dated before its order's date.
- A harvest dated in the future.
- Editing a payment to move its date before the order date.

**Potential consequence**

Payments dated before their orders can distort historical "as of" reports.

### Recommended fix

Introduce appropriate date validation at the form and model levels.

---

## 15. Order list hides unpaid orders by default

**Status:** Confirmed

### Problem

The default period is "This month".

Therefore, the "Unpaid or partially paid" filter only shows unpaid orders from the current month.

Unpaid orders from previous months disappear from the filtered results.

### Recommended fix

- Add an "All time" period.
- Default to "All time" when a payment filter is selected.

---

## 16. The empty state never appears

**Status:** Confirmed

### Problem

`applied_filters` always contains "This month".

Consequently, `filters_active` is always `True`.

A brand-new system therefore displays:

> No orders match the selected filters.

Instead of:

> No orders recorded yet.

The Payment Register has the same issue.

### Recommended fix

Distinguish between default filters and filters explicitly applied by the user.

---

## 17. Crop Timeline can display negative opening days

**Status:** Confirmed

### Problem

In `FieldBoardView`, a partially harvested planting whose harvest window has passed, with harvests inside or after the window, can fall into the final `else` condition.

This can produce messages such as:

```text
Opens in -12 days
```

### Recommended fix

Display something more appropriate:

```text
Window closed 12 days ago, mark complete if done
```

---

## 18. Custom date ranges are unbounded

### Problem

A start date such as:

```text
0001-01-01
```

can cause `_month_starts` to generate approximately 24,000 rows for rendering.

### Recommended fix

Cap custom date ranges at approximately five years in the forms.

---

## 19. Existing harvest items can be unlinked

### Problem

Editing an existing order item allows users to blank the harvest field.

This breaks the harvest-to-sale relationship.

### Recommended fix

Disallow unlinking a harvest once it has been linked to an order item.

---

## 20. Plantings can be marked complete without harvests

### Problem

`PlantingCompleteView` allows a planting to be marked as fully harvested even when it has zero recorded harvests.

A failed crop can therefore appear as successfully harvested.

### Recommended fix

Consider introducing a separate status:

- Fully harvested
- Abandoned/failed

---

## 21. Missing maximum value validators

### Problem

There are no maximum validators for:

- Quantity
- Unit price
- Field size

A 12-digit line total can also exceed what a 12-digit payment can settle.

### Recommended fix

Introduce reasonable maximum validators and ensure the maximum order total is compatible with the payment field's capacity.

---

## 22. Case-sensitive uniqueness constraints

### Problem

`crop_name` and `field_name` are case-sensitive unique fields.

This means both of these can exist:

```text
Tomatoes
tomatoes
```

The same issue applies to usernames.

Customers also lack duplicate checks, and their phone number is free text.

### Recommended fix

Use:

```python
UniqueConstraint(Lower(...))
```

for appropriate case-insensitive uniqueness constraints.

Consider introducing suitable customer duplicate checks as well.

---

# Security and Operations

## 23. No password change or reset flow exists

### Problem

`accounts/urls.py` does not provide a password change or reset flow.

An administrator sets the initial password, and users cannot subsequently change it themselves.

### Recommended fix

At minimum, integrate Django's:

```python
PasswordChangeView
```

A password reset flow should also be considered.

---

## 24. No login throttling

### Problem

There is no login throttling in either:

- The application.
- `/admin/`.

### Recommended fix

Consider a database-backed tool such as `django-axes`, which is suitable for serverless environments.

---

## 25. Django admin bypasses application guard rails

### Problem

`Order`, `OrderItem`, and `Payment` can be edited or deleted through Django admin without:

- Overpayment validation.
- Audit entries.
- Notifications.

Additionally, `OrderAdmin.list_display` performs several queries per row.

### Recommended fix

Either:

- Make the relevant admin classes read-only for editing and deletion.
- Or route changes through the application layer.

Also optimize the queries performed by `OrderAdmin.list_display`.

---

## 26. Missing production security settings

### Problem

The following settings are missing or need attention.

First, configure:

```python
SECURE_PROXY_SSL_HEADER = (
    "HTTP_X_FORWARDED_PROTO",
    "https"
)
```

Behind Vercel, Django may otherwise interpret requests as HTTP.

Then consider configuring:

```python
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = ...
SECURE_SSL_REDIRECT = True
```

### Recommended action

Run:

```powershell
python manage.py check --deploy
```

Review the resulting deployment warnings before enabling the settings.

---

## 27. Testing app remains publicly routed

### Problem

The testing app is still accessible through:

```text
/testing/
```

This was previously noted.

### Recommended action

Review whether this route should remain accessible in production.

---

## 28. Stale comment in settings.py

### Problem

A comment says the database connection lifetime is zero, but the actual default is 60.

### Recommended fix

Update the comment to match the implementation.

---

## 29. Neon compute usage

### Problem

An open dashboard tab polls every 60 seconds.

This could keep the Neon database awake around the clock.

### Recommended fix

Consider increasing:

```python
DASHBOARD_REFRESH_SECONDS
```

to 300 seconds or more.

---

## 30. Minor performance issue: Planting.status

### Problem

`Planting.status` executes a query per planting when harvests are not prefetched.

This affects the harvest list's upcoming panel.

### Recommended fix

Prefetch the required harvest data to avoid unnecessary database queries.

---

# Tests to Add

These tests should prove or disprove the findings marked for verification and protect the important business rules.

| # | Test | Expected result |
|---|---|---|
| 1 | A line of `3.33 × 1.11` | Rounded total is correct, and an exact payment settles it. |
| 2 | Edit order prices so the new total falls below the amount paid | Update is rejected. |
| 3 | Sell more than a harvest's quantity | Sale is rejected. |
| 4 | Lower harvest quantity below the amount already sold | Update is rejected. |
| 5 | Update an order and inspect its audit snapshot | `new_values["total_amount"]` equals the sum of the new item totals. |
| 6 | Customer named `Mama's & Sons` in email | Email body contains the unescaped name. |
| 7 | `SALES_SUMMARY_FREQUENCY="weekly "` and `EMAIL_USE_TLS="true\n"` | Both values behave correctly. |
| 8 | Planting with `harvest_complete=True` | Absent from the digest. |
| 9 | Partially harvested planting past its window | No negative-day text appears on the board. |
| 10 | Order with `payment_due_date < order_date` | Rejected. |
| 11 | `maturity_days=10**9` | Rejected by validation instead of causing a crash. |

---

# Data Checks to Run First

These are read-only checks to execute through the production helper before implementing the relevant financial changes.

**PowerShell:**

```powershell
python prod_manage.py shell -c "from decimal import Decimal; from apps.sales.models import OrderItem, Order; C=Decimal('0.01'); print('4dp lines:', sum(1 for i in OrderItem.objects.all() if (i.quantity*i.unit_price)!=(i.quantity*i.unit_price).quantize(C))); print('overpaid orders:', sum(1 for o in Order.objects.with_totals() if o.annotated_balance<0)); print('orders due before order date:', Order.objects.filter(payment_due_date__lt=__import__('django').db.models.F('order_date')).count())"
```

This checks:

1. Existing order items with more than two decimal places in their calculated totals.
2. Orders whose outstanding balance is negative.
3. Orders whose payment due date precedes their order date.

---

# Suggested Order of Work

The audit recommends the following implementation sequence.

| Priority | Items | Work |
|---|---|---|
| 1 | 6 and 7 | Environment-variable helpers and plain-text email escaping. |
| 2 | 1, 2 and 4 | Line rounding, order-total validation and audit snapshot consistency. |
| 3 | 3 and 5 | Sales-versus-harvest stock validation and planting validators. |
| 4 | 8–11 | Digest filtering, notification admin and moving email sending out of requests. |
| 5 | Remaining items | Validation, UI improvements, security and operational improvements. |

## Initial Implementation Recommendation

The smallest and safest starting point is:

- **Tier 2, Item 6:** Environment-variable helpers.
- **Tier 2, Item 7:** Plain-text email autoescaping.
- **Tier 1, Item 1:** Line-total rounding.
- **Tier 1, Item 4:** Audit snapshot consistency.

These provide a manageable initial change set without immediately introducing larger changes to business logic.

---

**Final note from the audit:** Any implementation should be delivered as a tested change set. The production data checks should precede changes to financial calculations.
