# Task: Implement Payment Editing and Deletion

## Objective

Implement a complete payment-management workflow in the Agribusiness Management System.

Currently, users can record payments against customer orders, but they cannot edit or delete existing payment records.

I want authorized users to be able to:
1. Record payments (existing functionality).
2. Edit previously recorded payments.
3. Delete previously recorded payments.

The goal is to give authorized users control over correcting payment records without compromising the integrity of order financial calculations or existing business rules.

## 1. Authorization and permissions

Payment management must be available to everyone who is authorized to access the Sales module.

The intended permission matrix is:

| Role | View payments | Add payments | Edit payments | Delete payments |
|---|---|---|---|---|
| Administrator | Yes | Yes | Yes | Yes |
| Sales Manager | Yes | Yes | Yes | Yes |
| Farm Manager | No | No | No | No |
| Harvest Manager | No | No | No | No |
| Staff | No | No | No | No |
| Trusted Superuser | Yes | Yes | Yes | Yes |

Important:
- Do not make payment deletion or editing exclusive to Sales Manager.
- Both Administrator and Sales Manager must have the necessary permissions.
- Preserve existing permissions for all other roles.
- Do not grant permission to delete orders or order items as part of this task.
- Enforce permissions in the views, not just through hidden template links.
- Update the existing role synchronization mechanism so production groups receive the revised permissions.

## 2. Payment editing

Implement a dedicated payment-editing workflow.

Requirements:
- Introduce a `PaymentUpdateView` following existing project conventions.
- Reuse the existing payment form where appropriate.
- Allow authorized users to edit the payment amount and payment date, along with any other currently editable payment fields.
- Validate submitted data using the existing form/model validation conventions.
- Return users to the relevant order detail page after a successful update.
- Display an appropriate success message.

## 3. Payment deletion

Implement a dedicated payment-deletion workflow.

Requirements:
- Introduce a `PaymentDeleteView`.
- Use a confirmation page before deletion.
- Require an explicit POST request to confirm deletion.
- Include CSRF protection.
- Display enough information to identify the payment and its associated order before confirmation.
- Explain that deletion changes the order's recorded payment total and outstanding balance.
- Display a success message after deletion.
- Return users to the relevant order detail page.

### Important security requirement

The deletion and editing URLs must identify both the parent order and the payment.

For example:

`orders/<int:pk>/payments/<int:payment_pk>/edit/`

`orders/<int:pk>/payments/<int:payment_pk>/delete/`

Constrain the payment queryset to the specified order. A user must not be able to manipulate URL parameters to edit or delete a payment belonging to another order.

## 4. Order detail interface

Update the existing payment history section in:

`templates/sales/order_detail.html`

For each payment, provide:
- An Edit action.
- A Delete action.

Only display these actions to users with the corresponding permissions.

Keep the existing payment history presentation and overall design language consistent with the rest of the application.

Create or update the necessary templates:
- `templates/sales/payment_form.html`
- `templates/sales/payment_confirm_delete.html`

Avoid unnecessary UI redesign.

## 5. Financial calculations and data integrity

This is particularly important.

The existing `Order` model calculates:
- `total_amount`
- `total_paid`
- `outstanding_balance`
- `status`

These are computed properties based on order items and associated payments.

Ensure that:
- Editing a payment immediately affects the calculated order balance.
- Deleting a payment immediately affects the calculated order balance.
- Payment status is recalculated correctly after either operation.
- No manual balance adjustments or redundant stored financial values are introduced.
- Existing order deletion protection is preserved.

Do not introduce unnecessary database fields or migrations.

## 6. Tests

Add appropriate tests covering:

### Authorization
- Administrator can edit and delete payments.
- Sales Manager can edit and delete payments.
- Farm Manager cannot access payment editing or deletion.
- Harvest Manager cannot access payment editing or deletion.
- Staff cannot access payment editing or deletion.
- Unauthorized POST requests cannot modify or delete payment records.

### Functionality
- Editing a payment successfully updates its values.
- Deleting a payment successfully removes it.
- GET requests to the deletion endpoint never delete records.
- Editing/deleting a payment through a manipulated URL cannot affect another order's payment.
- Order totals, outstanding balances, and payment statuses update correctly.
- Existing payment creation continues working.
- Existing order deletion safeguards remain intact.

Also update the role-permission tests to reflect the revised permission matrix.

## 7. Documentation

Update the relevant documentation to reflect the implemented behavior, particularly:
- `docs/architecture/user_roles_and_permissions.md`
- `docs/architecture/CODEBASE_GUIDE.md`

Document the new payment editing and deletion workflows and the revised role permissions.

## 8. Implementation constraints

Please follow these project-specific guidelines:

1. Inspect the existing implementation before making changes.
2. Follow established class-based view, URL, form, template, permission, and messaging conventions.
3. Prefer minimal, maintainable changes over introducing new abstractions.
4. Do not redesign unrelated parts of the application.
5. Do not introduce unnecessary JavaScript or dependencies.
6. Do not change existing business rules unrelated to payment management.
7. Preserve the existing order and payment data relationships.
8. Do not perform production database modifications or deployment actions.

## 9. Verification and final report

After implementation:

- Run the relevant sales and account tests.
- Run the complete Django test suite if practical.
- Run `python manage.py check`.
- Review the final diff for unrelated changes.

Report:
1. Files changed.
2. Implementation decisions.
3. Permission changes.
4. Tests executed and their results.
5. Whether migrations were necessary.
6. Any outstanding concerns or recommended manual verification steps.

Do not claim successful verification for tests or checks that were not actually executed.

The implementation is complete only when both Administrator and Sales Manager can safely edit and delete payments, while unauthorized roles remain blocked.