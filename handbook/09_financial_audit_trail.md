# 09 — The Financial Audit Trail

## 1. Concept: audit logging

An **audit log** answers "who changed what, when, from what to what?" for
sensitive records. Properties of a good one:

* **Append-only** (cannot be edited or deleted through the app).
* **Self-contained** — remains meaningful even if the thing it refers to (a
  customer, an order, a user) is later deleted.
* **Written atomically** with the change (no change without an entry; no entry
  without a change).
* **Readable** by humans.

## 2. What is audited

Orders and payments only:

| Event | Action | Where |
|---|---|---|
| Order created | `created` | `OrderFormsetViewMixin._save_order` |
| Order edited **and** values actually changed | `updated` | same (compares old/new snapshots) |
| Order deleted | `deleted` | `OrderDeleteView.form_valid` |
| Payment recorded / edited / deleted | `created/updated/deleted` | `PaymentCreateView`, `PaymentUpdateView`, `PaymentDeleteView` |

Not audited: production data (crops, plantings, harvests), customers, users.

## 3. The model (`apps/sales/models.py::FinancialAuditLog`)

| Field | Purpose |
|---|---|
| `actor` (FK, SET_NULL) + `actor_username` | The user; the **username text stays** if the account is deleted |
| `action` | created / updated / deleted |
| `record_type` | order / payment |
| `record_identifier` | Id **as a string** (survives deletion of the row) |
| `customer` (FK SET_NULL) + `customer_identifier` | Same trick |
| `order` (FK SET_NULL) + `order_identifier` | Same trick |
| `previous_values` / `new_values` | JSON snapshots |
| `description` | One-line summary, e.g. "Recorded payment #14 for order #57." |
| `created_at` | Timestamp |

Meta:

* `default_permissions = ()` — **no** add/change/delete/view permissions are
  generated, so nobody can be granted editing rights by accident.
* One custom permission: `view_sales_audit` (Administrator + Sales Manager).
* Four indexes (`created_at+action`, `record_type+record_identifier`,
  `order_identifier`, `customer_identifier`) for the filters on the audit page.

**Immutability:** `save()` raises `ValidationError` if the row already exists;
`delete()` always raises. ⚠️ Limits: `QuerySet.update()/delete()`, raw SQL, Django
admin shell commands and anyone with database access bypass this. It prevents
*accidental* and *app-level* changes, not a determined DBA.

## 4. Writing an entry (`apps/sales/audit.py`)

### Snapshots

`order_audit_snapshot(order)` returns a JSON-safe dict: customer id/name, dates
(ISO), total (string), and each item (`id`, crop id/name, harvest id, quantity,
unit, unit price, line total).

**Gotcha solved here:** items are re-read fresh and the total is **derived from
those rows**, because a prefetched `order.items` cache would still hold
pre-edit values (the audit findings doc item #4). Decimals are stored as strings.

`payment_audit_snapshot(payment)` → `{amount_paid, payment_date}`.

### `record_financial_audit(...)`

Creates the row. For **updates** it keeps only keys whose value changed
(`changed_keys`), so the log shows a small diff, not two full copies.

### Atomicity

Every call sits **inside** the same `transaction.atomic()` as the financial
change. If the audit insert fails, the order/payment change rolls back, so there
is never an unaudited money change.

## 5. Showing it to humans (two modules, one purpose)

Raw JSON is useless to a farm manager. Two presentation layers exist:

| Module | Used by | Output |
|---|---|---|
| `audit_story.py::build_audit_story(entry)` | Financial History **page** | A "story": headline ("Amina recorded a payment of TSh 50,000 on order #12 for Juma"), a money chip (`in`/`out`/`neutral`), field-by-field before→after changes, item added/removed/changed rows |
| `audit_presentation.py::present_audit_values(values, record_type)` | **Emails** (audit digest) | Display-ready label/value lists and item tables |

Both are defensive ("never raises on odd stored data"): legacy or malformed
rows still render. They intentionally hide internal keys (`id`, `*_id`,
`*_identifier`) and format money as `TSh 1,000,000`, dates as `3 March 2026`.
⚠️ The two modules duplicate some formatting helpers; a future clean-up could
merge them (low priority).

### The page (`FinancialAuditView`)

* Needs `sales.view_sales_audit`.
* Filters: period (default This month), actor ("Who"), action ("What
  happened"), record type, customer, order number.
* Groups entries by **day** with labels "Today", "Yesterday", or a long date.
* A summary row counts added / changed / removed / distinct people with
  conditional `Count(..., filter=Q(...))`.
* Each entry links back to its order when the order still exists.

CSS: `static/css/pages/financial-audit.css`. Template:
`templates/sales/financial_audit.html` with partial
`templates/sales/partials/audit_values.html`.

## 6. The daily "financial activity" email

`notifications/services.py::_queue_audit_digest` emails a summary of new audit
rows to people with order permissions (payment lines only for those who also
hold `view_payment`). It remembers a **watermark** (`last_audit_id` stored in the
latest delivery's context) so a missed cron day is simply caught up next time;
first ever run only looks back 24 h. The newest digest row is exempt from the
retention purge because it *is* the watermark. See `11`.

## 7. Reading old audit rows safely

Snapshots may have been written by older code. Anything that interprets them
(`audit_story`, `audit_presentation`) uses `.get()`, tolerates missing keys, and
falls back to "Not recorded". **Keep that property** when changing the snapshot
format; never assume new keys exist in old rows.

## 8. Changing what is audited

1. Add keys to the snapshot function (additive; keep old keys working).
2. Add labels to `LABELS` (`audit_story.py`) and `FIELD_LABELS` (`audit_presentation.py`).
3. If you add a new audited model, extend `RECORD_CHOICES` (a migration for
   choices), `FACT_KEYS` in `audit_story.py`, and the filter form.
4. Always write inside the same transaction; add a test that a failed audit rolls back.
