# farm_system Handbook — Start Here

> Written for **future me**, December 2026 snapshot. You are reading this because
> you left the project alone for a long time and now it looks like a maze.
> Breathe. Everything here was written from the actual code, and every decision
> has a reason. This handbook explains the reasons.

## What this application is (30 seconds)

**Agribusiness Management System ("Farm System")**: a web app that replaced paper
records on a farm in Tanzania. It tracks:

1. **Production**: fields, crops, plantings, harvests.
2. **Sales**: customers, orders (with line items tied to specific harvests), payments.
3. **Oversight**: a live dashboard, sales reports, CSV exports, an immutable
   financial audit history, and automatic email reminders.

Money is in **Tanzanian shillings (TSh)**. The farm's time zone is
**Africa/Dar_es_Salaam**. Hosting: **Vercel** (app) + **Neon** (PostgreSQL).

## The stack in one table

| Layer | Choice | Why (short version) |
|---|---|---|
| Language / framework | Python + **Django 6.0** | Batteries included: ORM, auth, forms, admin, migrations |
| Database | **PostgreSQL** (Neon in production) | Relational data, row locks, constraints |
| Pages | **Server-rendered Django templates** | Simple, fast on weak mobile networks, no JS framework to maintain |
| Styling | **Hand-written CSS** with design tokens | No build step; dark mode; mobile "card" tables |
| JavaScript | Small vanilla files | Only for preferences, nav drawer, dashboard polling |
| Hosting | **Vercel** serverless + **Vercel Cron** | Cheap, simple deploys from GitHub |
| Email | Django email backend (Gmail SMTP) | Daily digests and reminders |

## How to read this handbook

Read **01** and **02** first (the map). Then jump to whatever you are confused
about. Each file is self-contained and always follows the same pattern:
**the general web-dev concept → how Django solves it → how *this* project uses it
→ where in the code.**

| # | File | Read it when you need to understand… |
|---|---|---|
| 01 | `01_big_picture_and_request_lifecycle.md` | How one click becomes one page; the overall architecture |
| 02 | `02_project_structure_and_settings.md` | Folder layout, apps, `settings.py`, environment variables |
| 03 | `03_urls_views_and_class_based_views.md` | Routing, views, mixins, protected deletes |
| 04 | `04_models_orm_and_database_design.md` | Tables, relationships, constraints, queries, migrations |
| 05 | `05_business_rules.md` | Harvest windows, planting states, stock, money, due dates |
| 06 | `06_forms_and_validation.md` | Forms, formsets, the three layers of validation |
| 07 | `07_authentication_roles_permissions.md` | Login, roles, who can do what, account safeguards |
| 08 | `08_transactions_concurrency_and_integrity.md` | Locks, atomic saves, race conditions, idempotency |
| 09 | `09_financial_audit_trail.md` | The append-only audit log and its human-readable "stories" |
| 10 | `10_dashboard_reports_and_exports.md` | Dashboard, Crop Timeline, reports, CSV |
| 11 | `11_notifications_and_scheduled_jobs.md` | Email pipeline, cron, retries, unsubscribe |
| 12 | `12_templates_and_frontend.md` | Template inheritance, partials, JS files |
| 13 | `13_css_design_system_and_preferences.md` | Tokens, themes, mobile tables, icons, fonts |
| 14 | `14_deployment_and_operations.md` | Vercel, Neon, env vars, safe production migrations |
| 15 | `15_testing.md` | How the test suite is organised |
| 16 | `16_gotchas_known_issues_open_questions.md` | Traps, leftovers, things I could not verify |
| 17 | `17_resume_work_cookbook.md` | Step-by-step "how do I…" recipes |
| 18 | `18_glossary.md` | Every term, plain-language |

## If you only have one hour

1. `01` (15 min): the mental model.
2. `05` (15 min): the business rules; this is the *point* of the app.
3. `08` (15 min): why saves are written so carefully.
4. `17` (15 min): get it running locally.

## Conventions used in this handbook

* **File paths** are relative to the repository root (`apps/sales/models.py`).
* ✅ = confirmed by reading the code in December 2026.
* ⚠️ = could not be verified from the code I read; check before relying on it.
* "Today" in code comments means the farm's local date, not UTC.
* **Trust the code over older prose docs.** Several files in `docs/` were
  written earlier and have drifted (see `16`). This handbook describes the
  code as it was on **11 December 2026**.

## What this snapshot did *not* inspect in depth

Be honest with yourself about the limits of this handbook:

* The **test files** were not read line by line (their names and purposes are
  summarised from file names, the existing docs, and `config/tests.py`).
* A few small JS files (`password-toggle.js`, `sales-report-period.js`) and most
  individual page templates and page-level CSS were skimmed, not studied.
* `.env*` files were deliberately **not opened** (they hold secrets).
* The Vercel dashboard configuration (build settings, how static files are
  served) is not visible from the repository. See `14` and `16`.

## Where the older docs live

`docs/` in the repository contains earlier notes (architecture, deployment
checklist, production migration record, audit findings, agent briefs). They are
useful *history*. This handbook is the up-to-date *map*.
