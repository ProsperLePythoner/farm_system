# 10 — Dashboard, Crop Timeline, Reports and CSV Exports

## 1. Principle: read-only "views of the truth"

None of these features owns data. They **summarise** `Planting`, `Harvest`,
`Order`, `OrderItem`, `Payment` using database aggregation. This is the
payoff of "store facts, calculate results": new reports never need migrations.

Heavy lifting is done **in SQL** (`Sum`, `Count`, `annotate`, subqueries) rather
than in Python loops, so cost doesn't grow with the number of old records.

## 2. The dashboard (`apps/dashboard/`)

### Files
| File | Role |
|---|---|
| `services.py` | **All logic** — dataclasses + `build_dashboard(user)` |
| `views.py` | `DashboardView` (full page), `DashboardPanelsView` (HTML fragment), `DailyDigestCronView` |
| `templates/dashboard/dashboard.html` | Page shell + quick links |
| `templates/dashboard/_panels.html` | The panels (rendered both by the page and the fragment) |
| `static/js/dashboard.js` | Polling |
| `static/css/pages/dashboard.css` | Page-specific CSS (loaded via `extra_css`) |

### Permission-driven sections

```python
HARVEST_PERMS = (view_planting, view_crop, view_field, view_harvest)
SALES_PERMS   = (view_order, view_orderitem, view_customer)
```
`build_dashboard(user)` builds a **harvest section** only if the user holds all
`HARVEST_PERMS`, a **sales section** only for `SALES_PERMS`, and shows payment
figures (collected, outstanding, unpaid orders) only with `sales.view_payment`.
The dashboard therefore never shows more than the user could open elsewhere.
`attention_count` = open + missed windows + unpaid orders.

### `harvest_section(today)`
One query: `Planting.objects.with_harvest_window()` filtered to
`harvest_complete=False, abandoned=False`, `window_end >= today−30d` and
`window_start <= today+13d`, annotated with `Count("harvests")`. Then Python
classifies each planting:

| Class | Condition | Label example |
|---|---|---|
| `open` | start ≤ today ≤ end | "2 days left in window" / "Window ends today" |
| `soon` | start > today (flag `is_imminent` if within `HARVEST_REMINDER_LEAD_DAYS`) | "Window opens in 3 days" |
| `missed` | end < today **and no harvests** | "Window ended 5 days ago, nothing recorded" |

Constants: `AGENDA_DAYS = 14` (the strip of days), `MISSED_LOOKBACK_DAYS = 30`
(older misses are history, not tasks), `UNPAID_LIST_LIMIT = 8`.
`agenda` is a list of `AgendaDay` cells showing which crops are harvestable each
day.

### `sales_section(today, include_payments)`
Month-to-date sales (`Sum(line_total_expression())`), and if permitted:
collections this month, total outstanding & unpaid count (via
`Order.objects.with_outstanding_balance()`), and the 8 oldest unpaid orders.

### Reuse
The **daily email** calls the same `harvest_section()`, so "what the page says"
and "what the email says" cannot diverge. (`notifications/services.py::_harvest_context`)

### Live refresh without WebSockets

**Why polling:** Vercel serverless functions cannot hold a connection open, so
WebSockets/SSE are impractical. Polling the server every N seconds is the simple
equivalent. `static/js/dashboard.js` makes it cheap and polite:

* Interval = `DASHBOARD_REFRESH_SECONDS` (default 60; min 15 in JS), delivered
  to JS via `data-interval` on `#dashboard-live`.
* **Pauses while the tab is hidden** (`visibilitychange`), refreshes on return
  if data is older than one interval.
* **ETag / 304:** `DashboardPanelsView` hashes the rendered HTML (SHA-1) as the
  ETag; the browser sends `If-None-Match`; unchanged → empty `304`. Saves
  bandwidth on weak mobile connections. `Cache-Control: private, no-cache` stops
  shared caches storing one user's figures.
* **Exponential backoff** on failures (60 s → 2× → … max 10 min), "Offline.
  Showing the last update; retrying." status text.
* **Session expiry detection:** `redirect: "manual"` + status 401/403 stops
  polling and tells the user to reload and sign in.
* Manual **Refresh** button; `online` event triggers an immediate refresh.
* ⚠️ Cost note: an open tab polls the DB every minute, which can keep Neon's
  compute awake (see `16`; raise `DASHBOARD_REFRESH_SECONDS` to save).

## 3. Crop Timeline / Field Board (`FieldBoardView`, `templates/crops/field_board.html`)

A visual timeline of every planting per field, with status colours.

* Query params: `weeks` ∈ {4, 14, 26, 48}, `crop` (id), `q` (search ≤ 100
  chars), `view` ∈ {timeline, all}. **Invalid values return HTTP 400** (they are
  validated in `get()` before rendering), including checking the crop exists.
* One query for plantings (`select_related("crop","field")` +
  `prefetch_related` harvests, ordered), then Python builds per-planting display
  data:
  * `day_indicator` text ("Opens in 3 days", "Day 2 of 3", "Missed 4 days ago",
    "Harvesting complete", "Window closed N days ago, mark complete if done").
  * Positions as percentages along the timeline for growth bar, window marker and
    harvest events (clamped 0–100).
  * `accessible_label` — a full sentence for screen readers.
* **Stable crop colours without storing them:**
  `sha256(crop_name.casefold())[0] % 6` picks one of six brand colours
  (`FIELD_BOARD_CROP_COLORS`). Same crop → same colour forever, no DB column.
* Summary cards: planting count, active fields, open windows, opening-soon (≤ 7
  days), missed windows; a **donut chart** built with a CSS `conic-gradient`
  string computed in the view; an 8-week harvest-activity bar chart; a "needs
  picking" list.
* "Finished" statuses (`fully_harvested`, `abandoned`) are hidden unless
  `view=all`.
* Page CSS: `static/css/pages/field-board.css`.

## 4. Sales reports (`apps/sales/reports.py`, `SalesReportView`)

`build_sales_report(period, user)` returns a `SalesReport` dataclass:

* `total_sales` (Σ line totals for orders dated in the period), `order_count`,
  `average_order_value`.
* `crop_breakdown`: `values("crop__crop_name","unit").annotate(Sum quantity, Sum value)`
  plus `share_percent`.
* `monthly_trend`: `TruncMonth(...)` grouped sales **and** collections, with a
  row for every month in the range (`_month_starts`).
* **Only if the user has `view_payment`:** `collections_total`, `payment_count`,
  `current_period_outstanding`, `outstanding_as_of_end`, `overdue_as_of_end`.
  Others get `None` (the template and CSV hide those columns).

See `05` §7 for the two-date-axis explanation. The same function powers the
page, the CSV and the **weekly sales-summary email** (the email builds one
report per distinct permission level, not per person).

Period selector UX: `static/js/sales-report-period.js` (shows custom date fields
only for "Custom dates" — ⚠️ inferred from name/docs, not read in detail).
Page CSS: `static/css/pages/sales-reports.css`.

## 5. List pages with filters

`OrderListView`, `PaymentRegisterView`, `FinancialAuditView` share a shape:

1. Build a filter form from GET (inject default period).
2. If invalid → `queryset.none()` + helpful `period_explanation`.
3. Otherwise filter by date range via `reporting_period`, then optional filters.
4. Context: the form, `selected_period`, `period_ranges` (a human string per
   preset, "Showing March 1, 2026 – March 31, 2026"), `applied_filters` (chips),
   `pagination_query`, `filters_active` (is there *any* data? — distinguishes
   "No orders yet" from "No orders match").
5. Payments' search: customer name `icontains` **or** order number (strips a
   leading `#`, guards the int range ≤ 2147483647 to avoid DB overflow).
6. `PaymentRegisterView` shows a total using `aggregate(Sum)` on the **whole
   filtered set**, not just the current page.

## 6. CSV exports

| URL | View | Content |
|---|---|---|
| `/sales/export/orders.csv` | `OrderExportView` | `order` rows + `item` rows |
| `/sales/export/payments.csv` | `PaymentRegisterExportView` | payment rows + final `total` row |
| `/sales/export/report.csv` | `SalesReportExportView` | summary / crop / monthly rows |

Characteristics: same filters as the page; invalid filters → **400** (never
silently export everything); payment columns omitted without `view_payment`;
streaming; BOM; ISO dates; Decimals as given; formula-injection guard;
filenames include type and date/period. Synchronous (large datasets are slower;
no background job).

Export is also the intended **data-backup path** if the Neon free tier is ever
exhausted (idea from `observations.md` "Sales Seasons" notes).
