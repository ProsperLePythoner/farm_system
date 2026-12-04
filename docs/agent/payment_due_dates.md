# Task: Implement Payment Due Dates for Sales Orders

## Objective

Allow authorised sales users to record and manage the date by which a customer is expected to pay for an order.

This information will eventually support overdue-payment reports, scheduled email reminders, and better sales management.

Implement this as a focused feature. Do not build the email notification service or reporting system in this task.

## 1. Investigate the existing implementation first

Inspect the current codebase before making changes, particularly:

- `apps/sales/models.py`
- `apps/sales/forms.py`
- `apps/sales/views.py`
- `apps/sales/urls.py`
- Order creation and editing templates
- Order detail template
- Existing sales permissions and role definitions
- Existing sales tests
- Relevant documentation

Check the current Git branch and working-tree state. Preserve unrelated changes and existing functionality.

Reuse the existing order creation and editing workflows wherever possible.

## 2. Data model

Add an optional payment due date to the `Order` model.

Requirements:

- Use an appropriate Django date field.
- Allow the field to be empty because not every customer will have an agreed payment deadline.
- Do not confuse the due date with `order_date`, `created_at`, or individual `Payment.payment_date` values.
- Generate and apply the required migration.

The due date applies to the outstanding balance of the entire order. Customers must still be able to make multiple payments against that order.

Do not introduce instalment schedules or a separate payment-plan system.

## 3. Order creation and editing

Allow authorised users to:

- Set a payment due date when creating an order.
- View the currently recorded due date.
- Change the due date when editing an order.
- Clear the due date if an agreed deadline no longer applies.

The field should be optional.

Do not prevent users from recording an order with a past due date. This may be necessary when entering historical records or correcting existing data.

Preserve all existing order validation and payment calculations.

## 4. Payment status and overdue logic

The system should be able to distinguish:

- No due date recorded.
- Payment not yet due.
- Payment due today.
- Payment overdue.
- Order fully paid.

An order is overdue only when:

1. A due date exists.
2. The due date is earlier than the current local date.
3. The order still has an outstanding balance.

A fully paid order must never be classified as overdue, even if its due date has passed.

A partially paid order remains subject to its original due date until its outstanding balance reaches zero, unless an authorised user changes that date.

Use the existing derived financial totals. Do not introduce independently stored payment-status values that could become inconsistent with the actual payments.

Keep date comparisons timezone-aware and consistent with Django's local-date conventions.

## 5. User interface

Display the payment due date clearly in:

- Order creation form.
- Order editing form.
- Order detail page.
- Order list, where it can be added without making the table unnecessarily cluttered.

Where appropriate, distinguish overdue orders from orders that are not yet due.

Do not rely on colour alone to communicate overdue status. Include readable text.

Preserve the existing design system and accessibility conventions.

## 6. Permissions

Follow the existing sales permission architecture.

Only users authorised to manage sales orders should be able to create or modify due dates.

Users with read-only sales access should be able to view the due date if they are authorised to view the corresponding order.

Do not weaken or bypass existing permission checks.

## 7. Tests

Add tests covering:

- Creating an order with a due date.
- Creating an order without a due date.
- Editing and clearing a due date.
- An order whose due date is in the future.
- An order due today.
- An overdue order with an outstanding balance.
- An overdue order that has been fully paid.
- A partially paid overdue order.
- An order without a due date.
- Permission restrictions on editing due dates.
- Existing order and payment functionality remaining intact.

Use controlled dates in tests rather than relying on whichever date the tests happen to run.

Run the relevant sales tests and the broader test suite where practical.

## 8. Future email-service compatibility

Do not implement email sending in this task.

However, structure the implementation so a future central notification service can reliably identify:

- Orders approaching their due dates.
- Orders due today.
- Orders with overdue outstanding balances.
- Orders that have become fully paid and should no longer receive reminders.

The future notification service must identify recipients through existing sales permissions. It must not disclose payment information to users who are not authorised to access it.

Do not place email-sending logic inside model save methods or individual views.

## 9. Documentation

Update relevant documentation to explain:

- What a payment due date represents.
- How it differs from an order date and payment date.
- How overdue status is determined.
- How multiple payments affect overdue status.
- Which roles can manage due dates.

Keep documentation consistent with the actual implementation.

## 10. Completion report

When finished, report:

1. Files changed.
2. Model and migration changes.
3. How due dates are created, edited, and displayed.
4. How overdue status is determined.
5. Permissions enforced.
6. Tests added and their results.
7. Any implementation decisions or limitations.

Do not expand this task into historical sales reports, payment reminders, email integration, or instalment scheduling. Those are separate priorities.