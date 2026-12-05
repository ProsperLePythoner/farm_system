# Task: Implement a Historical Payment Register

## Objective

Create a central payment register within the Sales section that allows authorised sales users to view, search, filter, and manage payment records across all customers and orders.

Currently, users must open individual order detail pages to inspect payment history. This feature should eliminate that limitation.

The register must work with historical records, including payments made years earlier.

## 1. Investigate the existing implementation

Inspect:

- `apps/sales/models.py`
- `apps/sales/views.py`
- `apps/sales/forms.py`
- `apps/sales/urls.py`
- Existing payment creation, editing, and deletion workflows.
- Order detail and payment history templates.
- Historical sales filtering and reporting implementation.
- Existing sales permissions and role definitions.
- Relevant tests and documentation.

Check the current Git branch and working-tree state. Preserve unrelated changes.

Reuse existing payment-management functionality wherever possible. Do not create duplicate payment-editing or deletion logic.

## 2. Payment register page

Create a dedicated payment register accessible from the Sales section.

Display payments in a table with the following information:

- Payment date.
- Customer name.
- Associated order/reference.
- Payment amount.
- Date the payment record was created, if useful.
- Available management actions.

Each payment should provide a convenient link to its associated order detail page.

The register should:

- Display the newest payments first by payment date.
- Use pagination, retaining the project's established pagination conventions.
- Have a useful empty state.
- Work on smaller screens.
- Follow the existing design system and accessibility conventions.

Do not make the table unnecessarily complicated.

## 3. Historical filtering and search

Support the following filters:

### Date range
- Start date.
- End date.
- Either boundary may be used independently.
- Both boundaries together should be inclusive.
- Use `Payment.payment_date`, not `Order.order_date`.

### Customer
Allow users to select a customer and see their payments across all associated orders.

### Order
Where practical, allow users to locate payments belonging to a particular order.

### Search
Provide a useful search mechanism for customer names and order references, using the actual fields available in the codebase.

Filters should work together.

Preserve active filters when users navigate between pages.

There must be no arbitrary one-year historical limit.

## 4. Payment totals

Provide a clear total for the currently filtered payment records.

For example, when a user selects a particular month and customer, the total should represent all payments matching those filters.

Requirements:

- Calculate totals using database aggregation.
- Use `Decimal`-safe monetary calculations.
- Ensure the total reflects the complete filtered result set, not merely the payments displayed on the current page.
- Clearly label the total as money collected during the selected payment-date period.

Do not confuse this figure with total sales or current outstanding balances.

## 5. Payment management actions

The register should allow authorised users to edit and delete individual payment records.

Follow the existing payment-management implementation.

The established requirement is that users who have access to the Sales section should be able to manage payment records, including editing and deletion, subject to the existing permission architecture.

Requirements:

- Preserve existing payment validation.
- Preserve transaction safety and concurrency protections.
- Prevent invalid payment amounts and overpayment.
- Recalculate derived order totals correctly after edits or deletions.
- Require an appropriate confirmation before deletion.
- Ensure direct URL access cannot bypass permissions.
- Keep the associated order's payment history consistent.

Do not introduce a new payment-management permission model unless the existing implementation demonstrably cannot support the requirement.

## 6. Financial integrity

A payment register is an operational record, not an audit trail.

For this phase:

- Do not permanently store duplicated totals that can become inconsistent.
- Do not change the existing financial calculation architecture unnecessarily.
- Do not introduce new payment statuses without a clear requirement.
- Preserve the relationship between payments and their orders.
- Ensure that editing or deleting a payment updates the order's derived financial figures correctly.

A future financial audit trail will address preserving historical changes and identifying who made them.

## 7. Technical and performance requirements

- Use Django ORM filtering and aggregation.
- Avoid loading all payments into Python before filtering.
- Avoid N+1 queries when retrieving customer and order information.
- Use appropriate `select_related()` calls.
- Keep filtering and aggregation logic outside presentation templates.
- Preserve the existing URL conventions.
- Avoid unnecessary dependencies.
- Do not interfere with existing order-detail payment history.
- Do not duplicate payment editing/deletion workflows.

## 8. Tests

Add tests covering:

### Register display
- Payments from multiple customers.
- Payments associated with multiple orders.
- Correct payment-date ordering.
- Pagination.
- Empty results.

### Filtering
- Start-date filtering.
- End-date filtering.
- Inclusive date boundaries.
- Customer filtering.
- Order filtering.
- Combined filters.
- Historical records older than one year.
- Filters preserved across pagination.

### Aggregation
- Correct total for all payments.
- Correct total for filtered payments.
- Total calculated across all matching pages, not just the current page.
- Multiple payments against one order.
- Payments against older orders included correctly.

### Payment management
- Editing a payment from the register.
- Deleting a payment from the register.
- Correct recalculation of order totals.
- Existing overpayment validation.
- Permission enforcement.
- Confirmation and safe deletion behaviour.

Run the relevant sales tests and the broader test suite where practical.

## 9. Documentation

Update relevant documentation to explain:

- Where the payment register is accessed.
- Available filters and search functionality.
- How payment totals are calculated.
- The distinction between payment dates and order dates.
- Which users can manage payment records.
- How the register relates to individual order payment histories.

## 10. Completion report

When finished, report:

1. Files changed.
2. New page, URL, and navigation changes.
3. Filters and search capabilities.
4. How payment totals are calculated.
5. How payment editing and deletion are integrated.
6. Permission checks.
7. Tests added and their results.
8. Any limitations or recommended follow-up work.

Keep the implementation focused on the historical payment register. Do not add CSV exports, period comparisons, email notifications, or financial audit logging in this task.