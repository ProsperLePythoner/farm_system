# Production Database Migration & Maintenance Record

**Project:** Agribusiness Management System (`farm_system`)\
**Repository:** `ProsperLePythoner/farm_system`\
**Production platform:** Vercel\
**Production database:** Neon PostgreSQL\
**Migration date:** 9 December 2026\
**Record status:** Migration reported successful; deployed application
reported operational

------------------------------------------------------------------------

## 1. Purpose

This document records the preparation, review, deployment coordination,
and production database migration carried out on 9 December 2026.

It serves two purposes:

1.  Preserve the reasoning and checks behind this production change.
2.  Provide a repeatable procedure for future Django production
    migrations.

The central principle is that **a successful local migration is not, by
itself, sufficient evidence that a production migration is safe**.
Production changes should be tied to a tested commit, reviewed migration
operations, a known database target, and a recoverable backup.

## 2. Executive summary

A substantial set of application changes introduced five unapplied
Django migrations. The changes were first applied and tested locally.
The relevant branch was pushed to GitHub, the resulting production
deployment was checked against the expected commit, and the full test
suite passed.

The production migration plan and generated SQL were reviewed before
execution. The production database had previously been checked
programmatically and found to contain user accounts but no operational
farm or sales records. A database backup had also been created and its
archive listing was checked.

The production migration command subsequently completed successfully,
according to the project owner. The deployed application was then
reported to be working as expected.

### Outcome

-   **Local test suite:** 284 tests passed.
-   **Production deployment:** Vercel reported a READY production
    deployment for the expected commit.
-   **Pending migrations reviewed:** Five.
-   **Production migration:** Reported successful by the project owner.
-   **Post-migration application check:** Deployed application reported
    working as expected.

> Record-keeping note: The exact terminal output from the successful
> `migrate` command and a post-migration
> `showmigrations`/`migrate --check` result were not included in the
> recorded conversation. Do not treat those specific verification
> outputs as archived evidence unless they are added later.

## 3. Application and deployment context

### 3.1 Project

The application is a Django-based agribusiness management system
intended to replace paper-based records for:

-   Crop and field management
-   Planting records
-   Harvest tracking
-   Customer records
-   Sales orders and order items
-   Payments
-   Notifications and operational reporting

The project prioritizes simplicity, reliability, fast data entry,
maintainability, and future scalability.

### 3.2 Production architecture

The relevant production setup at the time of this migration was:

-   Django application deployed on Vercel.
-   PostgreSQL database hosted by Neon.
-   Production environment variables loaded locally through
    project-specific environment files and a guarded management wrapper.
-   GitHub used as the source repository and deployment trigger.

The project uses `prod_manage.py` for production Django management
commands. The wrapper loads production configuration, checks that debug
mode is disabled, and requires the operator to type `PRODUCTION` before
proceeding.

**Important:** A matching database hostname is a useful connection
check, but it is not sufficient on its own. Before any production
command, verify the database identity and the environment configuration
as a whole.

## 4. Code readiness and release verification

### 4.1 Branch and commit

The feature work was initially on:

`feature/sales-history-and-reporting`

The changes were subsequently integrated into `main` and pushed to
`origin/main`.

The production release was associated with:

-   **Branch:** `main`
-   **Commit:** `8944aee3f9076f6bc6347727b7144ed728586266`
-   **Commit message:** `Fix crop lifecycle and reporting test failures`

The working tree was clean and synchronized with `origin/main` at the
time this commit was checked.

### 4.2 Test suite

The complete Django test suite passed:

**284 tests passed.**

The test fixes and decisions included:

-   Crop completion now requires at least one recorded harvest.
-   A planting with no harvest can be abandoned rather than incorrectly
    marked fully harvested.
-   Notification summary tests isolate the due-date reminder scheduler
    so unrelated reminder activity does not change the expected result.
-   Payment Register searches are not restricted by the five-year period
    limit used by applicable analytical/reporting forms.
-   A dedicated test covers the Payment Register's ability to search a
    broad historical date range.

The unrestricted Payment Register history search was an intentional
product decision. The period limit remains on the relevant reporting
forms.

### 4.3 Production deployment

The Vercel deployment metadata was checked against the expected commit.

Recorded deployment details:

  ------------------------------------------------------------------------------------------------------------
  Property                            Recorded value
  ----------------------------------- ------------------------------------------------------------------------
  Project                             `farm-system`

  Deployment ID                       `dpl_ANNxUTTBJxR4YbGpuqjZqozheqPY`

  Deployment URL                      `https://farm-system-1x1dp1kth-prosperlepythoners-projects.vercel.app`

  Branch                              `main`

  Commit                              `8944aee3f9076f6bc6347727b7144ed728586266`

  Target                              Production

  State                               READY
  ------------------------------------------------------------------------------------------------------------

This verified the deployment's reported state and commit association. It
did not, by itself, establish that every application workflow or
database operation was healthy.

## 5. Production migration inventory

The production migration plan listed five unapplied migrations across
four Django apps.

  --------------------------------------------------------------------------------------------------------------
  App                     Migration                                                     Main effect
  ----------------------- ------------------------------------------------------------- ------------------------
  `accounts`              `0001_sync_sales_role_access`                                 Synchronizes
                                                                                        Administrator and Farm
                                                                                        Manager sales
                                                                                        permissions

  `crops`                 `0004_alter_crop_maturity_days`                               Updates
                                                                                        `Crop.maturity_days`
                                                                                        validators

  `crops`                 `0005_planting_abandoned_crop_crop_name_ci_unique_and_more`   Adds planting
                                                                                        abandonment state and
                                                                                        data constraints

  `notifications`         `0002_notificationoptout`                                     Creates notification
                                                                                        opt-out records

  `sales`                 `0005_alter_orderitem_unit_price`                             Updates
                                                                                        `OrderItem.unit_price`
                                                                                        validation
  --------------------------------------------------------------------------------------------------------------

### 5.1 `accounts.0001_sync_sales_role_access`

This is a Python data migration rather than a schema migration.

It performs two targeted permission updates:

1.  If the `Administrator` group exists:
    -   Finds or creates the `sales` content type for
        `financialauditlog`.
    -   Finds or creates the `view_sales_audit` permission.
    -   Assigns that permission to the Administrator group.
2.  If the `Farm Manager` group exists:
    -   Removes permissions associated with the specified customer and
        sales models:
        -   `customer`
        -   `order`
        -   `orderitem`
        -   `payment`
        -   `financialauditlog`

It does not delete users, groups, or business records.

**Rollback consideration:** The reverse operation is `RunPython.noop`.
Reversing this migration does not automatically restore permissions
removed from Farm Manager or remove the permission granted to
Administrator. If a rollback is ever considered, permissions must be
reviewed and restored deliberately.

### 5.2 `crops.0004_alter_crop_maturity_days`

This migration changes the model's `maturity_days` validation rules. The
generated SQL was a no-op, which is expected when only application-level
validators change and the underlying database field definition remains
the same.

The validator change does not itself create a PostgreSQL constraint
enforcing the same range. Application validation and database
constraints are separate mechanisms.

### 5.3 `crops.0005_planting_abandoned_crop_crop_name_ci_unique_and_more`

This was the migration with the most significant database-level changes.

It:

-   Adds a non-null Boolean `abandoned` field to `crops_planting`,
    initially defaulting existing rows to `false`.
-   Creates a unique functional index on `LOWER(crop_name)` for
    `crops_crop`.
-   Creates a unique functional index on `LOWER(field_name)` for
    `crops_field`.
-   Adds a check constraint preventing a planting from being both
    `abandoned` and `harvest_complete`.

The case-insensitive unique indexes mean that names differing only in
letter case cannot coexist. For example, `Maize` and `maize` are treated
as duplicates.

The check constraint enforces this invariant at the database level:

-   `abandoned = true` and `harvest_complete = true` is invalid.
-   Either state individually, or neither state, is permitted by this
    particular constraint.

The project had previously checked production programmatically and found
no operational records, only user accounts. That substantially reduced
the risk of existing crop, field, or planting records conflicting with
these new constraints.

### 5.4 `notifications.0002_notificationoptout`

This migration creates `notifications_notificationoptout` with:

-   An auto-generated primary key
-   A `category` field (`varchar(32)`)
-   A `created_at` timestamp
-   A foreign key to `auth_user`

It also adds:

-   A uniqueness constraint on `(user_id, category)`.
-   A supporting index on `user_id`.

This is an additive schema change. The reviewed SQL did not drop
existing tables or delete records.

### 5.5 `sales.0005_alter_orderitem_unit_price`

The migration updates `OrderItem.unit_price` validation. Its generated
SQL was a no-op, indicating no underlying database column alteration was
required.

As with the maturity validator, do not assume that a model validator
automatically becomes a database-level constraint.

## 6. Pre-migration SQL review

The following read-only Django commands were used to inspect the SQL
Django intended to execute:

``` powershell
python prod_manage.py sqlmigrate crops 0005_planting_abandoned_crop_crop_name_ci_unique_and_more
python prod_manage.py sqlmigrate crops 0004_alter_crop_maturity_days
python prod_manage.py sqlmigrate notifications 0002_notificationoptout
python prod_manage.py sqlmigrate sales 0005_alter_orderitem_unit_price
```

The production wrapper requested the operator to type `PRODUCTION` for
each command. The SQL was reviewed before the migration was executed.

The review looked for:

-   Unexpected table or column deletion
-   Destructive or irreversible schema operations
-   New uniqueness constraints that might reject existing records
-   New check constraints that might reject existing records
-   Foreign-key changes
-   Unexpected data migration behavior

The reviewed SQL showed:

-   One new Boolean column and three constraints/indexes in the crops
    app.
-   One new notification opt-out table, one uniqueness constraint, one
    foreign key, and one supporting index.
-   No SQL changes for the two validator-only migrations.

The Python source of `accounts.0001_sync_sales_role_access` was
separately inspected because `sqlmigrate` does not show the full
behavior of a Python `RunPython` operation.

## 7. Production data assessment

Before migration, the production database was checked programmatically.
The recorded result was:

**No operational farm or sales data; only user accounts were present.**

This mattered because the crop migration introduced case-insensitive
uniqueness and a check constraint. Existing operational records could
otherwise have caused the migration to fail.

The data assessment should be repeated before future migrations whenever
new constraints, required fields, foreign keys, or data transformations
are introduced.

Do not assume a database is empty simply because the application appears
unused. Verify the relevant tables and invariants directly.

## 8. Backup and recovery preparation

A production database backup had been created at:

``` text
C:\Django_projects\Farm\backups\farm_system_pre_migration.dump
```

Recorded backup details:

-   PostgreSQL custom-format archive.
-   Created using `pg_dump` 18.4 against PostgreSQL 18.7.
-   File size recorded as 72,418 bytes.
-   `pg_restore --list` completed successfully.
-   The archive listing contained 166 TOC entries.

### What this verification establishes

A successful `pg_restore --list` confirms that the archive can be read
and its table-of-contents entries can be listed.

### What it does not establish

It does **not** prove that the archive can be fully restored into a
working PostgreSQL database.

For stronger recovery assurance, periodically perform a test restore
into a separate temporary database and verify that the restored database
can be opened and queried.

### Future backup procedure

Before a high-impact production migration:

1.  Create a fresh backup immediately before the maintenance window.
2.  Record its full path, size, timestamp, PostgreSQL tool version, and
    target database identity.
3.  Run `pg_restore --list` for a custom-format archive.
4.  Keep a separate copy outside the development computer.
5.  For critical changes, test restoration into an isolated database.
6.  Confirm whether any production writes occurred after the backup was
    taken.

Never restore a backup over production merely to test it.

**Evidence limitation:** The backup's archive listing was verified. A
full restore test and the presence of an independent off-device copy
were not established in the recorded migration notes.

## 9. Production migration execution

The production migration was executed through the guarded wrapper:

``` powershell
python prod_manage.py migrate
```

The wrapper required the operator to type `PRODUCTION` before
continuing.

The project owner reported that the migration completed successfully.

The deployed application was subsequently reported to be working as
expected.

For future records, preserve the complete terminal output from the
migration command. It provides direct evidence of which migrations
Django applied and whether any operation raised an error.

## 10. Post-migration verification

The application was reported to be working as expected after migration.
The following checks should be used as a repeatable post-migration
checklist and recorded individually.

### 10.1 Django migration state

Run:

``` powershell
python prod_manage.py showmigrations
python prod_manage.py migrate --check
```

Expected result:

-   The five migrations listed in Section 5 are marked applied.
-   `migrate --check` exits successfully and reports no unapplied
    migrations.

`showmigrations` displays Django's recorded migration state.
`migrate --check` checks whether migrations remain unapplied; it does
not prove every database object is intact.

### 10.2 Permission verification

Verify that:

-   Administrator has `view_sales_audit`.
-   Farm Manager does not have the restricted customer and sales
    permissions.
-   Other group permissions remain as intended.
-   Existing user memberships and superuser status remain intact.

Use the project's established permission verification script where
available. Avoid manually editing permissions just to make the check
pass.

### 10.3 Application smoke tests

Check the deployed application using ordinary application workflows:

-   Sign in and sign out.
-   Open the dashboard.
-   Open crop and field pages.
-   Open planting and harvest pages.
-   Open customer and sales pages using an account authorized for those
    areas.
-   Open the sales financial audit history using an authorized
    Administrator account.
-   Open notification settings and verify that the notification opt-out
    functionality loads.
-   Confirm that no unexpected server errors appear.

Use test records only where necessary, and clearly identify and remove
them through normal application workflows if they are created.

### 10.4 Operational monitoring

After deployment and migration:

-   Review Vercel runtime/function logs for new exceptions.
-   Check application health and important pages.
-   Watch for database connection errors.
-   Confirm that scheduled jobs and notification workflows still
    operate.
-   Check that no unexpected permission-denied errors affect authorized
    users.

A page loading successfully is useful evidence, but it does not replace
checks of background jobs, permissions, or less frequently used
workflows.

## 11. Reusable procedure for future production migrations

Use this sequence for future releases.

### Phase A --- Local readiness

-   [ ] Confirm the intended Git branch.
-   [ ] Review the working tree and uncommitted changes.
-   [ ] Run the full test suite.
-   [ ] Review migration files and dependencies.
-   [ ] Apply migrations locally against a representative database.
-   [ ] Check that the application starts and critical workflows work.
-   [ ] Commit and push the exact release candidate.

### Phase B --- Release verification

-   [ ] Record the exact commit SHA.
-   [ ] Confirm the production deployment uses that SHA.
-   [ ] Confirm the deployment is READY.
-   [ ] Check that no newer or unintended deployment has replaced it.
-   [ ] Confirm production environment variables point to the intended
    database.

### Phase C --- Database preparation

-   [ ] Confirm the production database identity and host.
-   [ ] Inspect the pending migration plan:

``` powershell
python prod_manage.py migrate --plan
```

-   [ ] Generate SQL for schema migrations:

``` powershell
python prod_manage.py sqlmigrate <app_label> <migration_name>
```

-   [ ] Inspect Python data migrations manually.
-   [ ] Identify destructive, irreversible, or data-dependent
    operations.
-   [ ] Run read-only checks for data conflicts.
-   [ ] Create a fresh production backup.
-   [ ] Verify the backup archive and recovery plan.
-   [ ] Confirm whether production writes occurred after the backup.

### Phase D --- Execution

-   [ ] Confirm the maintenance window and operator authorization.
-   [ ] Reconfirm the production database target.
-   [ ] Execute the migration through the guarded production wrapper:

``` powershell
python prod_manage.py migrate
```

-   [ ] Read the complete output.
-   [ ] Do not interrupt a migration while it is executing.
-   [ ] Record the applied migration names and any warnings.

### Phase E --- Verification

-   [ ] Run `showmigrations`.
-   [ ] Run `migrate --check`.
-   [ ] Verify affected permissions and data invariants.
-   [ ] Smoke-test important application workflows.
-   [ ] Check runtime logs and background jobs.
-   [ ] Record the outcome, evidence, and any follow-up work.

### Phase F --- Documentation

-   [ ] Update this record with the release commit and deployment ID.
-   [ ] Record the backup filename, timestamp, size, and verification
    result.
-   [ ] Record the exact migration output or attach it to the
    maintenance record.
-   [ ] Record post-migration checks and their results.
-   [ ] Document any incidents, deviations, or manual corrections.
-   [ ] Do not mark a check complete merely because it was planned.

## 12. Failure handling and rollback principles

A failed migration requires diagnosis before further action.

1.  Preserve the complete terminal output and identify the migration
    that failed.
2.  Determine whether Django rolled back the current migration
    transaction. Do not assume every operation is transactional in every
    database or migration configuration.
3.  Inspect the actual database schema and Django migration records
    before retrying.
4.  Do not manually delete rows from `django_migrations` or drop tables
    to force Django forward.
5.  Do not blindly run `migrate <app> <previous_migration>` as a
    rollback strategy.
6.  Review reverse migration behavior. Python migrations with
    `RunPython.noop` are not automatically reversible in the
    business-data sense.
7.  If a restore is necessary, plan it as a controlled recovery
    operation with a clear target, a verified backup, and an
    understanding of data written after the backup.
8.  After recovery, verify application behavior and database consistency
    before reopening normal use.

### Important distinction

**Rolling back application code is not the same as rolling back a
database.**

A previous application version may not be compatible with a newer
schema. Conversely, restoring an older database can discard records
created after the backup. Code rollback and database recovery must
therefore be planned together.

## 13. Project-specific safeguards

The following practices are particularly important for this project:

-   Use `prod_manage.py` for production management commands rather than
    relying on whichever `.env` file happens to be loaded by a normal
    local command.
-   Verify the Neon production host before any mutating command.
-   Keep production secrets out of Git and documentation.
-   Preserve the distinction between Administrator, Farm Manager,
    Harvest Manager, Sales Manager, and Staff permissions.
-   Treat permission migrations as business-critical changes, not merely
    housekeeping.
-   Test crop lifecycle rules against both application validation and
    database constraints.
-   Preserve the Payment Register's intended broad historical search
    behavior when modifying reporting date filters.
-   Keep backups separate from the working repository and development
    machine.
-   Prefer small, reviewable migrations over combining unrelated schema
    changes.
-   Document irreversible data migrations and their recovery
    implications before deployment.

## 14. Migration record --- 9 December 2026

  Item                                      Recorded result
  ----------------------------------------- --------------------------------------------
  Release branch                            `main`
  Release commit                            `8944aee3f9076f6bc6347727b7144ed728586266`
  Vercel deployment                         `dpl_ANNxUTTBJxR4YbGpuqjZqozheqPY`
  Deployment state before migration         READY
  Full local test suite                     284 passed
  Pending migrations reviewed               5
  Production operational data               None reported; user accounts only
  Backup archive listing                    Verified with `pg_restore --list`
  Full backup restore test                  Not recorded
  Production migration command              Reported successful
  Deployed application after migration      Reported working as expected
  Post-migration `showmigrations` output    Not recorded
  Post-migration `migrate --check` output   Not recorded

### Evidence to add if available

For a complete audit trail, append or link:

-   Full output of `python prod_manage.py migrate`.
-   Full output of `python prod_manage.py showmigrations`.
-   Result of `python prod_manage.py migrate --check`.
-   Post-migration permission verification output.
-   Backup copy location and any restore-test report.
-   Post-migration smoke-test notes and relevant Vercel log review.

------------------------------------------------------------------------

## 15. Final operating principle

A production migration is complete only when the intended code is
deployed, the intended database has been changed, Django records the
expected migration state, and the application has been checked
afterward.

Keep the evidence. Record what actually happened, not merely what was
intended.
