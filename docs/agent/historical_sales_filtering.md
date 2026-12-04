# Task: Implement Historical Sales Filtering

## Project
Agribusiness Management System — Django

## Objective

Improve the Sales Orders page so authorised users can efficiently retrieve historical sales records across any period, including months and years in the past.

The existing implementation displays all orders, supports an unpaid-orders filter, and paginates results at 25 orders per page. It does not provide date-based or customer-based filtering.

This task addresses that limitation.

## 1. Initial investigation

Before making changes:

- Inspect the existing sales models, views, forms, URL configuration and templates.
- Inspect the existing pagination implementation.
- Review sales-related permissions and role definitions.
- Review existing tests and project documentation.
- Check the current Git branch and working-tree status.

Do not overwrite unrelated changes or assume the working tree is clean.

## 2. Required functionality

Extend the existing Sales Orders page to support:

### Date filtering
- Start date.
- End date.
- Both dates supplied together.
- Either date supplied independently.
- Historical dates without an arbitrary one-year restriction.

Use `Order.order_date` as the authoritative date for sales filtering.

### Customer filtering
Allow users to restrict results to a particular customer.

### Payment-status filtering
Preserve the existing unpaid/part-paid filter.

Where practical, support:
- All orders.
- Unpaid or partially paid orders.
- Fully paid orders.

Payment-related filtering and displayed financial information must respect the user's payment permissions.

### Filter combinations
Users must be able to combine date, customer and payment-status filters.

### Pagination
- Preserve active filters when navigating between pages.
- Maintain the existing 25-record page size unless there is a compelling technical reason to change it.
- Avoid loading every matching order into Python.

### Sorting
Provide sensible ordering, with newest orders appearing first by default.

## 3. Technical requirements

- Use Django ORM filtering.
- Use `select_related()` and existing `with_totals()` aggregation where appropriate.
- Avoid unnecessary database queries.
- Validate date inputs.
- Handle invalid date ranges gracefully.
- Prevent users from accessing information beyond their permissions.
- Do not introduce unnecessary dependencies.
- Preserve existing URL naming conventions and application architecture.
- Do not modify the financial calculation logic unnecessarily.

Filtering must happen at the database-query level.

Do not implement a custom reporting engine in this task.

## 4. User experience

The filtering interface should be straightforward and accessible.

Users should be able to:
- Enter a date range.
- Select a customer.
- Select a payment status.
- Apply filters.
- Clear filters.

Display the currently applied filters clearly.

The page should communicate when no records match the selected criteria.

Keep the existing visual design conventions.

## 5. Testing requirements

Add or update tests covering:

1. Orders within a selected date range.
2. Orders exactly on the start date.
3. Orders exactly on the end date.
4. Start-date-only filtering.
5. End-date-only filtering.
6. Invalid date inputs.
7. Start date later than end date.
8. Customer filtering.
9. Payment-status filtering.
10. Combined filters.
11. Pagination preserving filters.
12. Permission restrictions.
13. Historical orders from previous years.

Ensure existing sales tests continue passing.

## 6. Future email-service compatibility

Do not implement email notifications in this task.

However, preserve the following architectural requirements:

The future notification service must be able to identify relevant sales events and notify all eligible users based on their permissions.

Relevant future events include:
- New sales orders.
- Significant payment activity.
- Outstanding balances requiring attention.
- Periodic sales summaries.

Payment-related notifications must never expose restricted financial information to users without the relevant permissions.

Avoid placing email-sending logic directly inside sales views or model save methods.

A central notification service will be introduced in a separate task.

Document any architectural considerations discovered during this implementation.

## 7. Documentation

Update relevant documentation to describe:
- Historical sales filtering.
- Available filters.
- How sales dates differ from payment dates.
- Any important implementation decisions.

Do not create unnecessary documentation files.

## 8. Completion criteria

The task is complete when:

- Historical sales can be retrieved using date filters.
- Customer and payment-status filters work.
- Filters can be combined.
- Pagination preserves filter selections.
- Permissions are correctly enforced.
- Existing functionality remains operational.
- Relevant tests pass.
- Documentation is updated.

## 9. Final report

Provide:

1. Files modified.
2. Summary of implementation decisions.
3. Tests executed and their results.
4. Any outstanding issues.
5. Recommended next implementation task.

Keep changes focused. Do not expand this task into the full reporting system.