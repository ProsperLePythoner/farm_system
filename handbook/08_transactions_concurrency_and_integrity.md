# 08 — Transactions, Concurrency and Data Integrity

This is the chapter that explains why the save methods look "over-engineered".
They aren't; they are defending against real failure modes.

## 1. Concepts

* **Transaction:** a group of database changes that succeed **all together or
  not at all** (the "A" in **ACID**: Atomicity). If an error occurs midway,
  everything is rolled back.
* **Race condition:** two requests run at nearly the same moment and each makes
  a decision based on data the other is about to change.
* **Lock:** a way to make the second request *wait* until the first finishes.
* **Idempotency:** doing the same operation twice has the same effect as once
  (vital for retries).

Django tools:

| Tool | Meaning |
|---|---|
| `transaction.atomic()` | Open a transaction (nested = savepoint) |
| `select_for_update()` | `SELECT … FOR UPDATE`: lock matched rows until the transaction ends |
| Exceptions inside `atomic()` | Roll back; catch them *outside* the `with` |
| `get_or_create` / unique constraints | Idempotent inserts |
| `F()` expressions in `update()` | Atomic in-database arithmetic |

> `select_for_update()` only works **inside** `atomic()` and only with a real
> database (PostgreSQL ✅; that's one reason there's no SQLite fallback).

## 2. The races this app defends against

### Race 1 — Two people sell the last of a harvest

*Without locks:* A and B both check "100 kg left", each sells 80 kg → 160 kg sold.

*Defence (`OrderFormsetViewMixin._save_order`, `apps/sales/views.py`):*

```
with transaction.atomic():
    (edit only) lock the Order row; snapshot previous values
    lock_harvests(ids)            # SELECT … FOR UPDATE, ordered by pk
    save order + items
    problems = stock_problems(...)  # re-check with everything now visible
    if problems: raise StockShortfall   → whole transaction rolls back
    (edit only) re-read totals; if balance < 0: raise OrderTotalBelowPaid
    write audit row
```
Second request blocks at `lock_harvests` until the first commits, then its
re-check sees the new totals and fails cleanly with a message. The exceptions
(`StockShortfall`, `OrderTotalBelowPaid`) are caught **outside** the `atomic`
block in `form_valid`, converted to form errors, and nothing was saved.

**Deadlock avoidance:** harvest rows are always locked in **ascending pk order**
(`.order_by("pk")`). If two transactions lock the same rows in the same order,
they can't wait on each other in a cycle.

### Race 2 — Two payments overpay an order

`PaymentCreateView.form_valid`:

```
with transaction.atomic():
    lock the Order row
    fresh = Order.objects.with_totals().get(pk=…)    # re-read after lock
    if amount > fresh.outstanding_balance: add_error → form_invalid (nothing saved)
    save payment
    write audit row
```
`PaymentUpdateView` and `PaymentDeleteView` lock the order (and payment) too.
Because order edits also lock the order row, **payments and order edits are
serialised**: a concurrent payment cannot slip in between an order's total
check and its commit.

### Race 3 — Editing a harvest while a sale is being saved

`HarvestUpdateView.form_valid` locks the harvest row, recomputes `sold`, and
refuses to go below it. Sales lock the **same** harvest rows, so one waits for the
other.

### Race 4 — Removing the last administrator

`UserUpdateView.form_valid` and `user_toggle_active` lock **all user rows**
(`list(User.objects.select_for_update().order_by("pk"))`) before counting active
trusted administrators. Two admins demoting each other simultaneously can't both
succeed.

### Race 5 — Delete vs. new payment

`OrderDeleteView.form_valid` locks the order row, re-checks "has payments?"
inside the transaction, writes the audit record, then deletes.

### Race 6 — Two cron runs / retries sending the same email

See §4 and `11`.

## 3. The "check–lock–recheck" pattern

1. **Check early** (form) → friendly message, no lock held while the user thinks.
2. **Lock** only at save time, as briefly as possible.
3. **Re-check** with fresh data under the lock.
4. **Write** everything (including the audit entry) in the *same* transaction.
5. Anything raised ⇒ rollback ⇒ the world is unchanged.

This is why every `form_valid` for money/stock looks like it validates twice:
the first pass is for UX, the second for correctness.

## 4. Idempotent notification delivery

`NotificationDelivery` is an **outbox**: queue rows first, send later.

* `UniqueConstraint(event_key, recipient_identifier)` + `get_or_create` means
  queueing the same event for the same person twice creates **one** row.
  `event_key` examples: `harvest-digest:2026-12-11`,
  `due-date:57:2026-12-20:overdue-3-days`, `audit-digest:831`.
* **Atomic claim:** before sending, a single conditional `UPDATE … WHERE
  status IN (pending, failed) AND next_attempt_at <= now AND attempt_count < max`
  sets `status=sending` and `attempt_count+1`. `claimed == 0` means someone else
  got it. This is an *optimistic lock* — no `select_for_update` needed.
* **Crash recovery:** rows stuck in `sending` longer than
  `NOTIFICATION_STALE_ATTEMPT_MINUTES` are flipped to `failed` with immediate
  retry.
* **Exponential backoff:** retry delay = `base × 2^(attempt−1)`, capped at 7 days.
* Remaining theoretical risk: if a serverless function dies *after* SMTP accepted
  the message but *before* the status update, the stale-recovery path can resend
  → a rare duplicate email is possible. It's accepted.

## 5. Per-category savepoints

`run_scheduled_notifications` wraps each queue step
(`harvest digest`, `payment due reminders`, `sales summary`, `financial activity
digest`) in its own `transaction.atomic()` + `try/except`. A bug in one cannot
roll back or block the others; errors are collected into `queue_errors` and make
the cron response return **502** so Vercel shows the run as failed.

## 6. Data integrity beyond transactions

| Mechanism | Example |
|---|---|
| FK `PROTECT` | can't delete a planting that has harvests |
| Unique indexes on `Lower(name)` | "Maize" vs "maize" |
| `CheckConstraint` | planting can't be complete **and** abandoned |
| Snapshots | unit copied onto harvest and order item; audit stores names + identifiers |
| Immutable audit rows | `FinancialAuditLog.save/delete` raise |
| Derived values never stored | totals/windows/stock can't go stale |
| Whole-shilling rounding | no unpayable fractions |

## 7. Connection pooling & serverless interplay

* Each Vercel invocation may open a fresh DB connection; Neon's pooled endpoint
  multiplexes them. That's why `disable_server_side_cursors=True` and
  `conn_health_checks=True` are set (`02`).
* `select_for_update` needs a transaction-scoped lock; pgbouncer *transaction
  mode* keeps one connection for the duration of a transaction, so locks behave.
  ⚠️ Avoid session-level features (advisory session locks, `SET` commands) with
  a pooled connection.

## 8. Writing new money/stock code: checklist

- [ ] Do I read a value, decide, then write based on it? → lock + re-check.
- [ ] Lock multiple rows? → always in a consistent order.
- [ ] Raise exceptions *inside* `atomic()`, catch them *outside*.
- [ ] Write the audit row inside the same transaction.
- [ ] Add a test for the "second request sees the first" case (the existing
      tests such as `test_order_edit_guard.py` and `test_stock.py` are templates).
