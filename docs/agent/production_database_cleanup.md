# Task: Production Database Cleanup — Model Reconnaissance

## Objective

Audit the entire Django codebase to identify all database models and determine which records must be preserved or deleted during a one-time production database cleanup.

**Do not modify any files or database records. This is an investigation-only task.**

## 1. Model inventory

Inspect every installed application and identify:
- Every Django model.
- The application to which it belongs.
- Its purpose.
- Its important relationships with other models.

Do not restrict the investigation to the obvious farm applications.

## 2. Preservation requirements

Identify all models and records associated with:
- User accounts.
- User profiles and account-related information.
- Custom user roles.
- Group assignments.
- Django groups and permissions.
- Individual user permissions.
- Content types.
- Migration history.
- Other authentication and authorization dependencies.

Pay particular attention to how the existing Admin, Farm Manager, Harvest Manager, Sales Manager and Staff roles are implemented.

These accounts and their role assignments must remain unchanged.

## 3. Operational data

Identify every model containing operational farm data, including:
- Crops and fields.
- Plantings.
- Harvest records.
- Customers.
- Sales orders and order items.
- Payments.
- Notifications and other persisted operational records.

Identify any additional models that should be considered.

## 4. Relationship analysis

For every relevant foreign-key and many-to-many relationship, document:
- The source model.
- The related model.
- The `on_delete` behavior.
- Whether deleting one record could cascade into another.
- Whether `PROTECT` or `RESTRICT` constraints could prevent deletion.
- Any related records that require special consideration.

Inspect model definitions, migrations, signals and relevant business logic.

## 5. Final report

Produce a structured Markdown report containing:

1. Complete model inventory.
2. Models and records that must be preserved.
3. Models and records that should be deleted.
4. Models requiring further investigation.
5. Foreign-key dependency analysis.
6. Potential deletion hazards.
7. Recommended deletion strategy.

Clearly distinguish confirmed findings from assumptions.

## Restrictions

- Do not execute `flush`, `delete()` or raw SQL deletion statements.
- Do not modify production or development databases.
- Do not modify application code.
- Do not generate the cleanup management command yet.

The purpose is to establish an accurate deletion and preservation plan before implementation.