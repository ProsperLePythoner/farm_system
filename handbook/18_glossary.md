# 18 — Glossary

Plain-language definitions, grouped. "→" points to the handbook chapter.

## Farm / domain terms

| Term | Meaning |
|---|---|
| **Field** | A physical block/plot/greenhouse; size in acres → 04 |
| **Crop** | A crop *type* with maturity days and a harvest/sales unit |
| **Planting** | One crop planted in one field on a date |
| **Harvest** | One harvesting event from a planting (many allowed) |
| **Harvest window** | Planting date + maturity days, lasting 3 days → 05 |
| **Growing / Ready / Partial / Fully harvested / Abandoned / Missed** | Planting states → 05 |
| **Stock** | Harvested quantity − quantity sold (derived) → 05 |
| **Order / Order item** | A customer purchase / one line tied to a harvest |
| **Payment (installment)** | Money received against an order |
| **Outstanding balance** | Order total − payments |
| **TSh** | Tanzanian shilling; minimum payable amount 50 |
| **Period** | Reporting date range (this month, custom, …) |
| **Collections** | Payments received in a period (by payment date) |
| **Crop Timeline / Field board** | Visual per-field timeline of plantings → 10 |
| **Digest** | One email summarising many things |

## Web fundamentals

| Term | Meaning |
|---|---|
| **HTTP request/response** | Browser asks, server answers (method, URL, headers, body; status code) |
| **GET / POST** | Read vs. change-something request methods |
| **Status codes** | 200 OK · 302 redirect · 304 not modified · 400 bad request · 403 forbidden · 404 not found · 409 conflict · 500 server error · 502 bad gateway (used by cron on failure) |
| **Header** | Metadata on a request/response (`Authorization`, `ETag`, `Cache-Control`) |
| **Cookie / session** | Browser token ↔ server-side login state |
| **CSRF** | Attack making your browser submit a forged request; blocked by tokens → 01 |
| **XSS** | Injecting scripts into pages; prevented by auto-escaping → 12 |
| **ETag / 304** | Content fingerprint letting the server say "unchanged" → 10 |
| **Polling** | Client repeatedly asks for updates → 10 |
| **WebSocket** | Long-lived two-way connection (not used here) |
| **Redirect (PRG)** | Post/Redirect/Get to avoid duplicate submits → 01 |
| **Static files** | CSS, JS, fonts, images served unchanged |
| **Cache busting** | `?v=…` to force new file download → 12/13 |
| **Serverless** | Code runs on demand in short-lived functions → 14 |
| **Cron** | Scheduled job runner |
| **SMTP** | Protocol for sending email |
| **Environment variable** | Config supplied by the OS/host, outside code → 02 |
| **12-factor** | Config in env, stateless processes, etc. |
| **WSGI/ASGI** | Python web server ↔ app interface → 02 |
| **Progressive enhancement** | Works without JS, better with it → 12 |
| **Accessibility (a11y), ARIA** | Making UI usable with assistive tech |
| **WCAG AA** | Accessibility contrast/usability standard |
| **BOM** | Byte-order mark; makes Excel read UTF-8 CSV correctly |
| **Formula injection** | Spreadsheet cell starting with `=` executing as formula → 03 |

## Database

| Term | Meaning |
|---|---|
| **Relational DB / PostgreSQL** | Tables + relationships; the engine used |
| **Primary key / Foreign key** | Row id / reference to another row's id |
| **Constraint** | DB-enforced rule (unique, check, FK) |
| **Index** | Lookup accelerator |
| **Transaction / ACID** | All-or-nothing, consistent, isolated, durable changes → 08 |
| **Row lock (`FOR UPDATE`)** | Make others wait while you work on a row → 08 |
| **Race condition** | Two actors interfering by timing → 08 |
| **Deadlock** | Two transactions waiting on each other forever (avoided by lock ordering) |
| **Migration** | Versioned schema/data change → 04 |
| **Pooling (PgBouncer)** | Sharing DB connections among many clients |
| **Neon** | Hosted serverless PostgreSQL |
| **Branch (Neon)** | Instant copy-on-write DB copy; used as a recovery point |
| **Idempotent** | Repeating has no extra effect → 08 |
| **Outbox** | Queue table of work to do later → 11 |
| **Snapshot** | Copy of a value kept for history → 09 |
| **Watermark** | Marker of "processed up to here" (`last_audit_id`) → 11 |

## Django

| Term | Meaning |
|---|---|
| **Project vs app** | The whole site vs one feature package |
| **Settings** | Configuration module → 02 |
| **URLconf / route / namespace** | URL table / one entry / app prefix (`sales:`) → 03 |
| **View (FBV/CBV)** | Request handler function / class → 03 |
| **Mixin** | Small class adding behaviour via inheritance → 03 |
| **MRO** | Order Python searches base classes |
| **Template / context / block / include** | → 12 |
| **Context processor** | Function adding variables to every template → 02 |
| **Middleware** | Code wrapping every request/response → 02 |
| **Model / field / manager / QuerySet** | → 04 |
| **ORM** | Python ↔ SQL mapping |
| **`select_related` / `prefetch_related`** | Avoid N+1 queries → 04 |
| **`annotate` / `aggregate` / `F` / `Subquery`** | DB-side computation → 04 |
| **`on_delete` (PROTECT, CASCADE, SET_NULL)** | What happens to children when a parent is deleted → 04 |
| **`TextChoices`** | Enumerated choices for a field |
| **Validator / `clean()` / `clean_<field>()`** | Validation hooks → 06 |
| **ModelForm / Form / Formset / Management form** | → 06 |
| **Permission / Group** | `app.action_model` / named bundle (our *role*) → 07 |
| **`has_perm`, `perms`** | Permission checks in Python / templates |
| **Superuser** | Account that bypasses permission checks |
| **Management command** | Script run via `manage.py` (`setup_roles`, `send_reminders`) |
| **Signing (`django.core.signing`)** | Tamper-proof tokens (unsubscribe) → 11 |
| **Messages framework** | One-time flash messages → 01/12 |
| **Admin** | Auto-generated back-office at `/admin/` |
| **`TestCase` / `Client`** | Test tools → 15 |

## Project-specific names

| Name | Where / meaning |
|---|---|
| `ProtectedDeleteMixin` | `config/view_mixins.py`; safe deletes with 409 |
| `with_totals()` | `OrderQuerySet`; adds total/paid/balance |
| `with_harvest_window()` | `PlantingQuerySet`; SQL harvest dates |
| `with_stock()` | `HarvestQuerySet`; sold/remaining |
| `line_total_expression()` | DB formula for a line total |
| `round_tsh` / `MIN_AMOUNT` | `apps/sales/money.py` |
| `StockShortfall`, `OrderTotalBelowPaid` | Exceptions that roll back a save |
| `ROLE_PERMISSIONS` | `apps/accounts/roles.py` role matrix |
| `setup_roles` | Command syncing groups with the matrix |
| `get_role_names` | Cached role lookup per request |
| `FinancialAuditLog` | Immutable money-change history → 09 |
| `build_audit_story` | Human-readable audit text |
| `NotificationDelivery` / `NotificationOptOut` | Email outbox / opt-outs → 11 |
| `run_scheduled_notifications` | Entire daily email run |
| `prod_manage.py` | Guarded production management wrapper → 14 |
| `FarmPrefs` | JS API for theme/list preferences → 12 |
| `stack-tables` | `<html>` class that turns tables into cards → 13 |
| tokens | CSS variables in `tokens.css` → 13 |
