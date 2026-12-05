# Task: Implement Dedicated Sales Reports

## Objective

Build a dedicated Sales Reports section that allows authorised users to analyse the farm's sales performance, customer collections, crop-level sales, and outstanding receivables over selected periods.

This should be a functional reporting feature, not simply a redesigned dashboard.

Build on the existing historical sales filters and payment due-date implementation. Reuse existing models, query patterns, permissions, and financial calculations wherever appropriate.

Do not implement CSV exports, period comparisons, email notifications, or a historical payment register in this task.

## 1. Investigate the current implementation

Before making changes, inspect:

- `apps/sales/models.py`
- `apps/sales/views.py`
- `apps/sales/forms.py`
- `apps/sales/urls.py`
- Relevant sales templates.
- Existing dashboard sales calculations.
- Existing historical sales filtering.
- Payment due-date implementation.
- Existing permissions and role definitions.
- Relevant tests and documentation.

Understand how order totals, payment totals, outstanding balances, and crop quantities are currently calculated.

Check the Git branch and working-tree state. Preserve unrelated changes.

Do not introduce duplicate financial calculations if existing reusable logic can be extended safely.

## 2. Reporting page and navigation

Create a dedicated Sales Reports page within the existing sales section.

It should:

- Be accessible to users authorised to view sales records.
- Follow the existing permission architecture.
- Appear in the appropriate navigation area.
- Provide a clear reporting period selector.
- Display a useful empty state when there is no data.
- Work on desktop and smaller screens.
- Follow the existing UI design system.

Do not add unnecessary JavaScript dependencies or introduce a separate frontend framework.

## 3. Reporting period selection

Support:

- This month.
- Previous month.
- This quarter.
- This year.
- Previous year.
- Custom start and end dates.

Requirements:

- Custom date ranges must be inclusive of both selected dates.
- Users should be able to access historical periods without an arbitrary one-year limit.
- Validate invalid ranges and handle missing date boundaries gracefully.
- Display the selected reporting period clearly.
- Use Django's local-date conventions.
- Keep calculations consistent when a user selects a period in the past.

Avoid duplicating the historical order-list filtering interface unnecessarily. Reuse existing date-filtering conventions where appropriate.

## 4. Sales performance summary

Calculate the following for the selected period.

### A. Total sales

Use `Order.order_date` to determine which orders belong to the reporting period.

Display:

- Total sales value.
- Number of orders.
- Average order value.

Use the actual recorded order totals and existing financial logic.

### B. Customer collections

Use `Payment.payment_date` to determine which payments belong to the reporting period.

Display:

- Total money collected.
- Number of payments, if useful and supported by the data.

Important: collections must include payments made during the selected period against orders created before that period.

Do not restrict collections to orders whose order dates fall inside the selected period.

### C. Outstanding receivables

Provide a meaningful outstanding-balance figure.

Distinguish between:

1. Current outstanding balance on orders created during the selected sales period.
2. Outstanding balance across all orders as of the selected reporting period's end date.

For the historical as-of calculation:

- Include orders recorded on or before the selected end date.
- Include only payments recorded on or before that end date.
- Calculate the remaining balance using the order's recorded total and eligible payments.
- Do not count orders created after the selected end date.

Make the reporting labels explicit so users do not confuse current balances with historical balances.

### D. Overdue receivables

Use the payment due-date feature.

Calculate overdue balances as of the selected reporting period's end date.

An order should be considered overdue at that point only if:

- It has a recorded due date.
- Its due date is earlier than the reporting end date.
- It still has an outstanding balance as of that reporting date.

Fully paid orders must not contribute to overdue balances.

Orders without due dates must not be classified as overdue.

## 5. Crop-level sales performance

Provide a breakdown of sales by crop for the selected period.

Where supported by the existing data model, display:

- Crop name.
- Quantity sold.
- Sales value.
- Share of total sales.

Important considerations:

- Use `Order.order_date` to determine the reporting period.
- Use the actual order-item values, not current crop prices.
- Inspect how quantities and units are represented.
- Do not combine incompatible measurement units into one misleading total.
- Handle crops with no sales appropriately.

Use database-level aggregation rather than loading every order item into Python.

A simple chart may help users understand which crops contribute most to sales, but the underlying figures must remain readable and accessible without relying on the chart.

## 6. Monthly sales trend

Include a monthly trend within the selected reporting period.

At minimum, show:

- Sales value by month, grouped using `Order.order_date`.
- Collections by month, grouped using `Payment.payment_date`.

Keep these as separate series. Do not imply that an order and its eventual payment necessarily occur in the same month.

The trend should adapt to the selected period and handle months with no activity sensibly.

Avoid excessive chart complexity.

## 7. Technical and performance requirements

- Use Django ORM aggregation and annotation wherever practical.
- Avoid fetching entire tables and performing financial calculations in Python.
- Avoid N+1 database queries.
- Reuse existing query and financial-calculation helpers where appropriate.
- Keep sales and payment date filtering independent.
- Use `Decimal`-safe monetary calculations.
- Ensure all date boundaries are inclusive where intended.
- Do not introduce arbitrary historical limits.
- Avoid unnecessary dependencies.
- Keep reporting logic separate from presentation templates.
- Do not put substantial reporting calculations directly in views or templates.

If reusable reporting services are appropriate, place them in a suitable existing services module or a clearly organised reporting module.

Prefer a small number of well-defined functions over a complicated reporting framework.

## 8. Permissions and financial data

Follow the existing sales permission architecture.

- Users authorised to view sales records should be able to access the reports.
- Do not expose reports to users without the appropriate sales access.
- Respect any existing restrictions around financial information.
- Do not bypass permissions through direct URL access.

The future email service must also be able to reuse the same permission-aware reporting logic without exposing restricted financial information.

Do not implement email functionality now.

## 9. Tests

Add tests for:

### Reporting periods
- Current month.
- Previous month.
- Previous year.
- Custom date range.
- Inclusive start and end dates.
- Invalid date ranges.
- Periods containing no activity.
- Historical periods older than one year.

### Sales calculations
- Correct total sales based on order dates.
- Correct order count.
- Correct average order value.
- Orders outside the selected period are excluded.

### Collections
- Payments inside the selected period are included.
- Payments outside the selected period are excluded.
- Payments against older orders are included.
- Multiple payments are aggregated correctly.

### Receivables
- Current outstanding balances are calculated correctly.
- Historical outstanding balances use payments recorded on or before the selected end date.
- Orders created after the selected end date are excluded.
- Fully paid orders do not contribute to outstanding balances.

### Overdue balances
- Orders with future due dates.
- Orders due on the reporting end date.
- Orders overdue by the reporting end date.
- Partially paid overdue orders.
- Fully paid orders whose due dates have passed.
- Orders without due dates.

### Crop and trend reports
- Crop-level sales values.
- Quantity and unit handling.
- Monthly sales grouping.
- Monthly collection grouping.
- Months with no activity.

### Permissions
- Authorised users can access reports.
- Unauthorised users cannot access reports directly.

Run relevant sales tests and the broader test suite where practical. Preserve existing test behaviour.

## 10. Documentation

Update relevant documentation to explain:

- Where sales reports are accessed.
- Available reporting periods.
- How sales figures are calculated.
- How collections are calculated.
- The distinction between current and historical outstanding balances.
- How overdue receivables are determined.
- How crop-level performance is calculated.

Document important architectural decisions, particularly the independent use of order dates and payment dates.

## 11. Completion report

When finished, report:

1. Files changed.
2. New reporting pages, services, and navigation changes.
3. Metrics implemented and their exact definitions.
4. Important ORM aggregation decisions.
5. Permission checks.
6. Tests added and their results.
7. Any limitations or recommended follow-up work.

Do not expand this task into CSV exports, customer sales history, period comparisons, historical payment registers, or email notifications. Those remain separate roadmap items.