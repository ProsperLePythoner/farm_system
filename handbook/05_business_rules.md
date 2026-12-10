# 05 — Business Rules (the reason the app exists)

Every rule below is **implemented in exactly one place** so the page, the email,
the report and the CSV can never disagree. When you change a rule, change it
there and run the tests.

## 1. Harvest windows

**Rule:** A planting becomes harvestable `crop.maturity_days` after the planting
date, and the *expected window* lasts **three calendar days** (inclusive).

```
harvest_start = planting_date + crop.maturity_days
harvest_end   = harvest_start + 2 days        (3 dates in total)
```

* Python: `Planting.harvest_start`, `harvest_end` (`apps/crops/models.py`).
* SQL twin: `PlantingQuerySet.with_harvest_window()` → `window_start`, `window_end`.
* Shared constant: `HARVEST_WINDOW_EXTRA_DAYS = 2`. Change it **once** and both follow.
* **Never stored.** Edit a crop's `maturity_days` and every existing planting's
  window moves. That is intentional ("store facts, calculate results").
* The window is a planning aid, not a guarantee.

## 2. Planting lifecycle (a small state machine)

```
                       today < start
   (created) ─────────► GROWING
                       │ today ≥ start
                       ▼
                     READY ──(today > end, nothing harvested)──► "MISSED" (display only)
                       │ first Harvest recorded
                       ▼
                    PARTIAL  ── person clicks "mark complete" ──► FULLY_HARVESTED
   GROWING/READY/MISSED ── person clicks "mark failed" ─────────► ABANDONED
```

`Planting.status` priority order (first match wins):

1. `abandoned` → `"abandoned"`
2. `harvest_complete` → `"fully_harvested"`
3. has any `Harvest` → `"partial"`
4. today ≥ `harvest_start` → `"ready"`
5. otherwise → `"growing"`

`display_status` adds `"missed"` when status is `ready` **and** today >
`harvest_end`. `status_label` / `status_description` give the human text.

**Design decisions (all deliberate):**

* **Completion is explicit.** Having harvest rows does *not* make a planting
  "fully harvested" because farmers harvest repeatedly. A person decides
  (`PlantingCompleteView` or the checkbox on the edit form).
* **Can't complete with zero harvests** — otherwise a failed crop would look like
  a success in every report. Use **Abandon** instead.
* **Can't abandon once any harvest exists** — a poor harvest is still a harvest.
* **Can't be both** — enforced by a DB `CheckConstraint`.
* **"Missed" wording on the dashboard is "window ended, nothing recorded"**,
  because someone may simply not have entered the harvest yet.
* "Today" always means `timezone.localdate()` (farm-local).

Guards that protect history:

* `PlantingForm` **disables the crop field** once harvests exist (changing it
  would silently rewrite what was harvested/sold).
* `PlantingForm` refuses a planting date later than the earliest harvest.
* `Harvest.clean()` refuses a harvest date before the planting date.
* A planting with harvests cannot be deleted; an abandoned planting cannot
  receive harvests (`HarvestCreateView.dispatch`).

## 3. Harvest units

* `Crop.unit` is the **harvest and sales unit** (choice list).
* A `Harvest` **copies** the unit at creation (`HarvestCreateView.form_valid`).
  If someone later changes the crop's unit, past harvests keep their original label.
* `Planting.planting_qty_unit` is free text ("seeds", "kg") and is **not**
  comparable to harvest quantities — hence there is *no* cap like
  "harvest ≤ planted" (`docs/planning/observations.md` explains why).

## 4. Stock: you cannot sell what you did not harvest

**Rule:** For every harvest, `sum(order_item.quantity) ≤ quantity_harvested`.
Stock is **not** a separate table/ledger: it is *harvested − sold*, computed.

Where enforced (defence in depth):

| Layer | File | Behaviour |
|---|---|---|
| Dropdown hint | `HarvestChoiceField` (`sales/forms.py`) | Each option shows "… 120 kg left" or "sold out" |
| Form check | `BaseOrderItemFormSet.clean` + `stock_problems()` | Per-row message on *quantity*; this order's own existing lines are excluded so edits don't double-count |
| Save check | `OrderFormsetViewMixin._save_order` | Locks harvest rows, saves, **re-checks**, raises `StockShortfall` → rollback |
| Harvest edit | `HarvestForm.clean_quantity_harvested` + `HarvestUpdateView.form_valid` | Cannot lower a harvest below what is already sold (re-checked under a row lock) |
| Harvest delete | `HarvestDeleteView.is_deletion_blocked` + DB PROTECT | Cannot delete a harvest referenced by a sale |

Legacy: `OrderItem.harvest` is nullable for sales made before harvest tracking.
New lines **must** pick a harvest (`OrderItemForm.clean`). Such legacy lines
can't be attributed to stock.

Helper module: `apps/sales/stock.py` (`lock_harvests`, `stock_problems`,
`requested_from_items`, `StockShortfall`, `format_quantity`).

## 5. Money (Tanzanian shillings)

All rules live in `apps/sales/money.py`:

* **Smallest payable amount is TSh 50** → `MIN_AMOUNT`.
* **Every line total is rounded to a whole shilling**, halves up
  (`round_tsh`, `ROUND_HALF_UP`). The DB version is `Round(qty*price, 0)`.
  *Why:* without it `3.33 × 1.11 = 3.6963` displays as 3.70 but the customer pays
  3.69 and an unpayable 0.0063 remains forever (reminders would never stop).
* A **unit price** must be ≥ 50. An **order total** must be ≥ 50
  (`BaseOrderItemFormSet.clean`).
* A **payment** must be whole shillings, ≥ 50 **unless it settles the exact
  remaining balance** (so a TSh 30 remainder can still be cleared), must not
  exceed the outstanding balance, and its date cannot be in the future.
* Derived values (`Order`):

```
total_amount        = Σ line_total over items
total_paid          = Σ amount_paid over payments
outstanding_balance = total_amount − total_paid
status              = "pending" (paid == 0) | "partial" | "paid"
```

* **Editing an order cannot push the total below what is already paid**:
  `_save_order` re-reads totals under lock and raises `OrderTotalBelowPaid`
  (rollback) with: *"New total … is below the … already paid. Edit or delete the
  payments first."*
* **An order with payments cannot be deleted.**
* Payments are edited/deleted via the app (audited); the balance recalculates
  automatically because nothing is stored.

## 6. Payment due dates

`Order.payment_due_date` is optional: the agreed deadline for the **whole**
order (distinct from each payment's date).

`Order.payment_due_status`:

| Condition | Value |
|---|---|
| status is paid | `paid` |
| no due date | `no_due_date` |
| due date < today | `overdue` |
| due date == today | `due_today` |
| else | `not_yet_due` |

A fully paid order is **never** overdue; a partly paid one stays overdue until
the balance reaches zero. Reminder emails (see `11`) use this.

## 7. Reporting periods

`apps/sales/reports.py::reporting_period(period, start, end, today)` converts a
selector into an inclusive date range:

`this_month`, `previous_month`, `this_quarter`, `this_year`, `previous_year`,
`custom` (needs both dates).

Rules:

* A custom range must have start ≤ end and be **≤ 5 years** (`MAX_CUSTOM_PERIOD_DAYS`,
  `PeriodLengthMixin`) — otherwise a typo like year 0001 would try to render
  ~24,000 monthly rows.
* The **Payment Register intentionally has no 5-year cap** (a product decision:
  it must be able to search any historical date).
* **Two independent date axes:** *sales* follow `Order.order_date`;
  *collections* follow `Payment.payment_date` (payments on older orders count in
  the month received). "Outstanding as of period end" counts only payments up
  to that date.
* "Overdue as of period end": due date strictly before period end and positive
  balance then.
* Caveat: items have no revision history, so historical balances use *current*
  line totals with payments up to the period end.

## 8. Customers

* Same **name (case-insensitive)** + same **canonical phone** = duplicate and is
  rejected. Canonical phone: digits only, and Tanzanian `0712 345 678` →
  `255712345678` so `0712…` and `+255 712…` compare equal.
* Phone: 7–15 digits, only digits and `+ - ( ) .` and spaces.
* A customer with orders cannot be deleted.

## 9. Names

Crop and field names are whitespace-normalised and unique **ignoring case**
(`"Block  A "` → `"Block A"`; `Tomatoes` ≡ `tomatoes`).

## 10. Where to change what (cheat-sheet)

| Want to change… | Edit… |
|---|---|
| Window length / maturity limits | `HARVEST_WINDOW_EXTRA_DAYS`, `Crop.maturity_days` validators (+ migration for validators), tests |
| Planting states / labels | `Planting.status`, `display_status`, `status_label`, `status_description` + CSS tokens `--planting-status-*` + dashboard/field-board code |
| Minimum amount / rounding | `apps/sales/money.py` **and** `line_total_expression()` (DB) |
| Stock rule | `apps/sales/stock.py`, `_save_order`, `HarvestForm` |
| Reminder cadence | settings `PAYMENT_*`, `_due_reminder_kind` |
| Report periods | `reporting_period`, `REPORTING_PERIOD_CHOICES` |
