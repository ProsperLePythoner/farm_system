# Connecting a Local Django Project to Vercel Production

## 1. Purpose

This guide documents how to connect a local Django project to its Vercel production environment and access its production PostgreSQL database.

It covers:

- Linking a local project to an existing Vercel project.
- Inspecting production environment variables.
- Retrieving environment variables safely.
- Using a Neon connection string with Django.
- Running Django management commands against production.
- Inspecting and applying production migrations.
- Troubleshooting common Windows PowerShell and Vercel CLI issues.

The examples use the following project configuration:

| Setting | Value |
|---|---|
| Local project | `farm_system` |
| Local directory | `C:\Django_projects\Farm\farm_system` |
| Vercel project | `farm-system` |
| Vercel scope | `prosperlepythoners-projects` |
| Production database | Neon PostgreSQL |
| Python version | 3.13.1 |
| Virtual environment | `.venv` |
| Operating system | Windows |

Adjust these values when using the procedure with another project.

---

# 2. Prerequisites

Before starting, ensure you have:

1. A working local Django project.
2. Python installed.
3. An activated virtual environment.
4. Vercel CLI installed.
5. Access to the correct Vercel account.
6. Access to the production database through Neon.

### Verify the project directory

Open PowerShell and navigate to your Django project:

```powershell
cd C:\Django_projects\Farm\farm_system
```

Verify that `manage.py` exists:

```powershell
dir manage.py
```

### Verify Python

```powershell
python --version
```

### Verify the Python executable

```powershell
Get-Command python | Format-List CommandType,Name,Source,Definition
```

To list all Python executables found on the system:

```powershell
where.exe python
```

Ideally, the first executable should be inside the project's `.venv\Scripts` directory.

### Verify Vercel CLI

```powershell
vercel --version
```

---

# 3. Identify the correct Vercel project

Vercel CLI commands operate on a project. A local directory must be linked to the intended Vercel project before project-specific commands can work without an explicit project argument.

### List available projects

```powershell
vercel project ls
```

This displays the projects available under your Vercel account or team.

Identify the intended project carefully.

### Link the local directory

```powershell
vercel link
```

Follow the interactive prompts.

For this project, the choices were:

- Scope: `prosperlepythoners-projects`
- Existing project: `farm-system`

Vercel may also create a `.env.local` file and update `.gitignore` during linking.

This operation establishes the local project association. It does not deploy the application or migrate the database.

### Verify the link

```powershell
vercel env ls --environment=production
```

Expected output includes the project name and its configured production environment variables.

For example:

```text
Environment Variables found for prosperlepythoners-projects/farm-system

DATABASE_URL
DJANGO_SECRET_KEY
DJANGO_DEBUG
DJANGO_ALLOWED_HOSTS
```

The actual values should be hidden.

**Important:** Environment variable names being listed does not mean their values can necessarily be downloaded.

---

# 4. Understand Vercel environment variables

Vercel stores environment variables separately for different deployment environments.

Common environments include:

- Development
- Preview
- Production

For production database operations, use the Production environment.

### List production variables

```powershell
vercel env ls --environment=production
```

This is useful for checking whether required variables exist.

Common Django variables include:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string |
| `DJANGO_SECRET_KEY` | Django cryptographic secret |
| `DJANGO_DEBUG` | Debug mode setting |
| `DJANGO_ALLOWED_HOSTS` | Permitted hostnames |
| `DJANGO_SITE_URL` | Canonical application URL |

Other application-specific variables may also be required, such as email configuration.

Never share actual secret values in screenshots, messages, documentation, or Git commits.

---

# 5. Retrieve production environment variables

Vercel CLI supports downloading environment variables into a local file.

### Pull the production environment

```powershell
vercel env pull .env.vercel.production --environment=production
```

This creates:

```text
.env.vercel.production
```

### Important: Secret values may be withheld

Vercel may display a warning similar to:

```text
Secret values cannot be pulled from the production Environment.
Wrote "[SENSITIVE]" as placeholders for the remaining values.
```

This means the downloaded file may contain placeholders instead of actual credentials.

Do not assume that every variable in the file contains a usable value.

### Check whether a variable exists without displaying its value

For example:

```powershell
Select-String -Path .env.vercel.production -Pattern '^DATABASE_URL=' | ForEach-Object {
    "DATABASE_URL exists in the file."
}
```

To inspect the names of important variables:

```powershell
Select-String -Path .env.vercel.production -Pattern '^(DATABASE_URL|DJANGO_SECRET_KEY|DJANGO_DEBUG|DJANGO_ALLOWED_HOSTS)=' | ForEach-Object {
    ($_.Line -split '=', 2)[0]
}
```

These commands do not print the credentials.

---

# 6. Protect environment files with Git

Production environment files contain sensitive information.

They must never be committed to GitHub.

### Check whether a file is ignored

```powershell
git check-ignore .env.vercel.production
```

If Git prints the filename, the file is ignored.

If nothing is printed, add the following entry to `.gitignore`:

```gitignore
.env.vercel.production
```

Also ensure that other local environment files containing credentials are ignored, including:

```gitignore
.env
.env.local
.env.production.local
.env.vercel.production
```

Check each file individually when necessary:

```powershell
git check-ignore .env.production.local
```

Do not assume that one ignored environment file means all similarly named files are ignored.

---

# 7. Obtain the production database connection string

The production Django application uses PostgreSQL hosted by Neon.

The `DATABASE_URL` variable contains the database connection information.

Vercel may withhold this secret during an environment pull. In that situation, obtain the connection string through the authenticated Neon Console.

### Important distinction

A Neon connection string obtained directly from the Neon Console is not automatically guaranteed to be the same connection string used by the deployed application.

Verify that it belongs to:

- The correct Neon project.
- The correct production branch.
- The correct database.
- The intended database role.

For this project, the production hostname previously verified ended with:

```text
eu-west-2.aws.neon.tech
```

### Inspect the hostname without exposing credentials

With `python-dotenv` installed:

```powershell
python -c "from dotenv import dotenv_values; from urllib.parse import urlparse; u=urlparse(dotenv_values('.env.production.local')['DATABASE_URL']); print('Database host:', u.hostname); print('Database name:', u.path.lstrip('/'))"
```

This displays the hostname and database name, not the username or password.

Keep the connection string in:

```text
.env.production.local
```

Do not paste the connection string into source code or commit it to Git.

---

# 8. Run Django using the production environment

One important discovery during troubleshooting was that `vercel env run` did not successfully execute the intended Python command in the Windows PowerShell setup.

The documented command format was attempted:

```powershell
vercel env run -e production -- python manage.py showmigrations crops
```

However, Vercel CLI returned:

```text
Error: No command provided.
Use `--` to separate vercel options from your command.
```

Rather than repeatedly changing the Django configuration, a more reliable approach was established: load the required environment variables locally and launch Django through Python.

### Environment file arrangement

The working arrangement was:

| File | Contents |
|---|---|
| `.env.production.local` | Actual Neon `DATABASE_URL` |
| `.env.vercel.production` | Pulled Vercel production settings, potentially containing placeholders |

The two files are loaded in memory. No credentials need to be printed.

### Create a reusable helper script

Create:

```text
check_production_migrations.py
```

Use the following implementation:

```python
import os
import subprocess
import sys

from dotenv import dotenv_values

# Read the two environment files.
vercel_env = dotenv_values(".env.vercel.production")
neon_env = dotenv_values(".env.production.local")

# Combine the settings.
# Values in the Neon file take precedence.
values = {**vercel_env, **neon_env}

# Exclude missing values and Vercel placeholders.
env = os.environ.copy()

env.update({
    key: value
    for key, value in values.items()
    if value is not None and value != "[SENSITIVE]"
})

# Execute the requested Django management command.
result = subprocess.run(
    [
        sys.executable,
        "manage.py",
        "showmigrations",
        "crops",
    ],
    env=env,
)

sys.exit(result.returncode)
```

This script:

1. Loads the Vercel production environment file.
2. Loads the existing Neon environment file.
3. Combines their values.
4. Gives the Neon file precedence when variables overlap.
5. Excludes missing values and `[SENSITIVE]` placeholders.
6. Runs Django using the active Python interpreter.

The use of `sys.executable` ensures that Django runs through the Python interpreter currently associated with the activated virtual environment.

**Important:** This arrangement is suitable only when all required Django settings have valid values. If a required setting is missing or replaced by a placeholder, obtain its real value through an authorized source before proceeding.

### Execute the helper

```powershell
python check_production_migrations.py
```

The script can be adapted to run other management commands by changing the argument list passed to `subprocess.run`.

---

# 9. Verify the database connection

Before executing database-changing commands, verify that Django is actually connecting to the intended production database.

Useful checks include:

- Confirming the Neon hostname.
- Checking the database name.
- Checking that the Django command completes successfully.
- Confirming the expected migration history.

Do not rely exclusively on the existence of a `DATABASE_URL` variable. A connection string can point to the wrong Neon branch or database.

For important production operations, verify the target independently.

---

# 10. Inspect production migrations

Django migrations describe changes to the database schema.

Examples include:

- Creating a model table.
- Adding a database column.
- Changing a field definition.
- Removing a field.

When deployed code expects a database column that production does not have, database queries may fail.

### Display migration history

Run:

```powershell
python check_production_migrations.py
```

Example:

```text
crops
 [X] 0001_initial
 [X] 0002_alter_crop_maturity_days_alter_crop_unit
 [ ] 0003_planting_harvest_complete
```

Interpretation:

| Symbol | Meaning |
|---|---|
| `[X]` | Django records the migration as applied |
| `[ ]` | Django records the migration as unapplied |

An unapplied migration does not necessarily mean that the migration file is missing. It means Django has not recorded it as applied in the database's migration history.

---

# 11. Preview a production migration

Never apply an unfamiliar production migration blindly.

First inspect the migration plan.

Temporarily change the helper script's Django command to:

```python
result = subprocess.run(
    [
        sys.executable,
        "manage.py",
        "migrate",
        "crops",
        "--plan",
    ],
    env=env,
)

sys.exit(result.returncode)
```

Then run:

```powershell
python check_production_migrations.py
```

Example output:

```text
Planned operations:
crops.0003_planting_harvest_complete
    Add field harvest_complete to planting
```

This displays the operations Django intends to perform.

The `--plan` option does not apply migrations.

### Understand the migration before proceeding

Inspect the migration file itself.

For example:

```python
migrations.AddField(
    model_name="planting",
    name="harvest_complete",
    field=models.BooleanField(
        default=False,
        help_text="Mark explicitly when harvesting this planting has finished.",
        verbose_name="Harvesting complete",
    ),
)
```

This operation adds a Boolean field with a default of `False`.

Understand the consequences of the migration before applying it.

---

# 12. Back up production before changing its schema

Before executing a production migration, establish a recovery point.

For Neon, one option is to create a branch from the current production branch.

Example branch name:

```text
before-harvest-complete-migration
```

General procedure:

1. Open the Neon Console.
2. Select the correct Neon project.
3. Open the Branches section.
4. Create a new branch.
5. Select the actual production branch as its parent.
6. Choose the current data.
7. Create the branch.

Verify that the new branch exists and that its parent is the intended production branch.

A Neon branch is useful as a recovery point, but it is not a substitute for understanding the migration or maintaining an appropriate backup strategy.

---

# 13. Apply a production migration

Only proceed after:

- Confirming the correct database.
- Inspecting the migration file.
- Reviewing the migration plan.
- Establishing a recovery point.
- Confirming that the operation is appropriate for production.

Change the helper script to execute:

```python
result = subprocess.run(
    [
        sys.executable,
        "manage.py",
        "migrate",
        "crops",
    ],
    env=env,
)

sys.exit(result.returncode)
```

Then run:

```powershell
python check_production_migrations.py
```

Expected successful output:

```text
Operations to perform:
  Apply all migrations: crops

Running migrations:
  Applying crops.0003_planting_harvest_complete... OK
```

This executes the migration against the database configured by the supplied production environment.

### Verify afterward

Change the script back to:

```python
result = subprocess.run(
    [
        sys.executable,
        "manage.py",
        "showmigrations",
        "crops",
    ],
    env=env,
)

sys.exit(result.returncode)
```

Run it again:

```powershell
python check_production_migrations.py
```

Expected output:

```text
crops
 [X] 0001_initial
 [X] 0002_alter_crop_maturity_days_alter_crop_unit
 [X] 0003_planting_harvest_complete
```

All expected migrations should now be marked as applied.

---

# 14. Troubleshooting

## Problem A: Local directory isn't linked to Vercel

Error:

```text
Your codebase isn't linked to a project on Vercel.
```

Solution:

```powershell
vercel link
```

Choose the correct team and existing project.

Then retry:

```powershell
vercel env ls --environment=production
```

## Problem B: Vercel CLI reports "No command provided"

Error:

```text
Error: No command provided.
Use `--` to separate vercel options from your command.
```

The documented syntax is:

```powershell
vercel env run -e production -- python manage.py showmigrations crops
```

If this continues to fail, use the local environment-file method described in Section 8 rather than repeatedly changing commands or Django settings.

## Problem C: Vercel refuses to pull secret values

Warning:

```text
Secret values cannot be pulled from the production Environment.
```

Solution:

- Do not assume the placeholders are valid credentials.
- Preserve any existing working Neon connection string.
- Retrieve other required settings through authorized sources.
- Keep all production secrets in Git-ignored files.

## Problem D: Django connects to the wrong database

Possible causes:

- The wrong environment file was loaded.
- The `DATABASE_URL` points to another Neon branch.
- A local environment variable overrides the expected value.
- The wrong Vercel project is linked.

Verify the database hostname and database name without printing credentials.

## Problem E: Django reports an undefined column

Example:

```text
psycopg.errors.UndefinedColumn:
column crops_planting.harvest_complete does not exist
```

This can indicate that deployed Django code expects a column that has not been created in the production database.

Investigate:

1. The migration files included in the deployed code.
2. Production migration history.
3. The migration plan.
4. The actual production database schema.

Do not reset the database or delete existing records as a first response.

## Problem F: Migration is marked applied, but the column is still missing

Do not blindly rerun the migration.

Check:

- Whether Django is connected to the intended database.
- Whether the migration recorder contains the expected entry.
- Whether the actual PostgreSQL schema contains the column.

Investigate the discrepancy before attempting manual schema modifications.

---

# 15. Production safety checklist

Before running a database-changing Django command:

- [ ] Confirm the correct Vercel project.
- [ ] Confirm the correct Neon project and production branch.
- [ ] Verify the database hostname.
- [ ] Verify that required environment variables have real values.
- [ ] Inspect the relevant migration file.
- [ ] Run `migrate --plan`.
- [ ] Understand the operations Django intends to perform.
- [ ] Establish an appropriate recovery point.
- [ ] Apply only the intended migration.
- [ ] Verify migration history afterward.
- [ ] Test the live application.

## Commands that are generally read-only

| Command | Purpose |
|---|---|
| `vercel --version` | Check Vercel CLI |
| `vercel project ls` | List available projects |
| `vercel env ls --environment=production` | List production variable names |
| `git check-ignore filename` | Check whether Git ignores a file |
| `python manage.py showmigrations crops` | Inspect migration history |
| `python manage.py migrate crops --plan` | Preview migration operations |

## Commands that can change production

| Command | Effect |
|---|---|
| `python manage.py migrate` | Applies pending migrations |
| `python manage.py migrate crops` | Applies pending migrations for the crops app |
| Other Django management commands | May modify records depending on the command |

Always understand a command's effects before executing it against production.

---

# 16. Cleanup after troubleshooting

Once the operation is complete:

1. Remove temporary diagnostic scripts that are no longer needed.
2. Preserve the production environment files only if they are still needed.
3. Confirm all secret-bearing files remain Git-ignored.
4. Do not commit production credentials.
5. Keep a record of important production database changes.

For this incident, the temporary helper was:

```text
check_production_migrations.py
```

It can be removed after confirming that it is no longer needed.

---

# 17. Lessons from the production incident

The production outage was caused by a mismatch between the deployed Django code and the production database schema.

The deployed code expected:

```text
crops_planting.harvest_complete
```

But the production database did not contain that column.

The relevant migration was:

```text
0003_planting_harvest_complete
```

The investigation established that:

1. The Vercel deployment itself was successful.
2. Runtime logs revealed a PostgreSQL `UndefinedColumn` error.
3. The production database had not recorded migration `0003`.
4. The migration plan contained only the expected field addition.
5. A Neon recovery branch was created.
6. The migration was successfully applied.
7. Django subsequently reported no migrations to apply.
8. The live application became operational again.

**The central lesson:** Deploying new Django code and updating the production database schema are separate responsibilities. A successful deployment does not automatically guarantee that all required production migrations have been applied.

For future deployments, include production migration status in the deployment verification process.