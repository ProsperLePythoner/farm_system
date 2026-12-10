# 04 — Models, the ORM, and Database Design

## 1. Concepts

* A **relational database** stores data in **tables** (rows = records,
  columns = fields) linked by **foreign keys** (a column holding another row's
  id).
* An **ORM** (Object-Relational Mapper) lets you write Python classes instead
  of SQL. In Django, a `Model` class **is** a table; an instance **is** a row;
  a `QuerySet` is a lazy, chainable description of a query (SQL runs only when
  you iterate/evaluate it).
* **Migrations** are version-controlled scripts that evolve the schema from
  model changes: `makemigrations` writes them, `migrate` applies them.

## 2. Entity relationship overview

```mermaid
erDiagram
    FIELD   ||--o{ PLANTING : "has"
    CROP    ||--o{ PLANTING : "is grown as"
    PLANTING ||--o{ HARVEST : "produces"
    CUSTOMER ||--o{ ORDER : "places"
    ORDER   ||--o{ ORDER_ITEM : "contains"
    CROP    ||--o{ ORDER_ITEM : "identifies"
    HARVEST |o--o{ ORDER_ITEM : "supplies (stock)"
    ORDER   ||--o{ PAYMENT : "receives"
    USER    ||--o{ NOTIFICATION_OPT_OUT : "chooses"
    USER    ||--o{ NOTIFICATION_DELIVERY : "receives"
    ORDER   |o--o{ FINANCIAL_AUDIT_LOG : "history of"
    CUSTOMER|o--o{ FINANCIAL_AUDIT_LOG : "history of"
```

The chain that matters most:

```
Field ─┐
       ├─► Planting ─► Harvest ─► OrderItem ─► Order ─► Customer
Crop  ─┘                  ▲                      │
                          └── stock = harvested − sold      └─► Payment
```

## 3. Model by model

### `crops.Field` — a physical block
| Column | Notes |
|---|---|
| `field_name` | unique **and** case-insensitive unique (`Lower(field_name)` constraint) |
| `field_size` | Decimal(10,2), ≥ 0, **acres** |
| `notes` | optional |

### `crops.Crop` — a crop *type*
| Column | Notes |
|---|---|
| `crop_name` | unique + case-insensitive unique |
| `maturity_days` | positive int, validators 1…3650 (prevents date overflow) |
| `unit` | choices (`TextChoices`): g, kg, tonne, bag, crate, bunch, heads, pcs |
| `description` | optional |

### `crops.Planting` — "this crop in this field on this date"
| Column | Notes |
|---|---|
| `crop`, `field` | FK, **PROTECT** |
| `planting_qty_unit` | **free text** ("seeds", "kg"…) — deliberately *not* comparable with harvest units |
| `quantity_planted` | Decimal(12,2) ≥ 0 |
| `planting_date` | date |
| `notes` | |
| `harvest_complete` | bool; set **explicitly** by a person |
| `abandoned` | bool; the crop failed |
| DB `CheckConstraint` | `NOT (harvest_complete AND abandoned)` — can't be both |

Harvest window and status are **computed**, not stored (see `05`).

### `harvests.Harvest` — one harvesting event
| Column | Notes |
|---|---|
| `planting` | FK PROTECT, `related_name="harvests"` |
| `harvesting_date` | must not precede planting date (`clean()`) |
| `unit` | **snapshot** of the crop's unit at harvest time (survives later catalogue edits) |
| `quantity_harvested` | Decimal(12,2) ≥ 0.01 |
| `notes` | |
| Meta | `ordering = ["-harvesting_date", "-pk"]` |

### `customers.Customer`
`customer_name`, `customer_phone`, `customer_location` (optional), `notes`,
`created_at`. Duplicate prevention (same name + same canonical phone) is done in
the form, not the DB (see `06`).

### `sales.Order`
`customer` (PROTECT), `order_date`, `payment_due_date` (nullable), `notes`,
`created_at`, `updated_at`. **No total column.** Totals, paid, balance and status
are derived.

### `sales.OrderItem`
| Column | Notes |
|---|---|
| `order` | FK **CASCADE** (items die with their order) |
| `crop` | FK PROTECT |
| `harvest` | FK PROTECT, **nullable** — null only for legacy sales entered before harvest tracking |
| `unit` | snapshot |
| `quantity` | ≥ 0.01 |
| `unit_price` | ≥ TSh 50 (`MIN_AMOUNT`) |

`save()` copies `crop` and `unit` **from the harvest** when one is linked, so the
line can never contradict its source.

### `sales.Payment`
`order` (PROTECT), `amount_paid` (≥ 0.01), `payment_date`, timestamps.
(The `payment_due` property is an unused placeholder.)

### `sales.FinancialAuditLog` — append-only history (see `09`)
`actor` (SET_NULL) + `actor_username` (kept forever), `action`, `record_type`,
`record_identifier` (string), `customer`/`order` (SET_NULL) plus their identifier
strings, `previous_values` / `new_values` (JSONField), `description`,
`created_at`. Four indexes. `default_permissions = ()` + one custom permission
`view_sales_audit`.

### `notifications.NotificationOptOut` / `NotificationDelivery` (see `11`)
Opt-outs are stored, not opt-ins. Deliveries are a queue/outbox table with a
uniqueness constraint `(event_key, recipient_identifier)`.

### `accounts`, `dashboard`
Define **no models**. Accounts uses Django's built-in `User`/`Group`/`Permission`
(no custom user model, so nothing to migrate when auth changes); dashboard reads
other apps' tables.

## 4. `on_delete` decisions (the most important column in the schema)

| Relationship | `on_delete` | Meaning |
|---|---|---|
| Planting → Crop / Field | PROTECT | Can't delete a crop/field that has plantings |
| Harvest → Planting | PROTECT | Can't delete a planting with harvests |
| OrderItem → Harvest | PROTECT | Can't delete a sold harvest |
| OrderItem → Crop | PROTECT | |
| Order → Customer | PROTECT | Can't delete a customer with orders |
| Payment → Order | PROTECT | Can't delete an order that has payments |
| OrderItem → Order | CASCADE | Deleting an (unpaid) order removes its lines |
| AuditLog → actor/customer/order | SET_NULL | History survives deletion of the thing it describes |
| OptOut → User | CASCADE | Personal settings leave with the user |
| Delivery → recipient | SET_NULL | Keeps the send record |

Principle: **PROTECT for facts others depend on, CASCADE only for pure
"children", SET_NULL for history.**

## 5. Validation lives at three levels (preview; details in `06`)

* **Field validators** (`MinValueValidator`) run in forms/`full_clean()` **but are
  not database constraints**. The migration record notes that changing a
  validator produced *no SQL*.
* **Model `clean()`** (e.g. harvest date ≥ planting date, order item crop must match
  harvest's crop). Only runs via forms/`full_clean()`, **not** on a bare `.save()`.
* **Database constraints** (real guarantees): unique indexes on `Lower(name)`, the
  planting check constraint, unique `(event_key, recipient)`, foreign keys.

## 6. Custom QuerySets — putting database math in one place

Pattern: subclass `models.QuerySet`, add methods, attach with
`objects = MyQuerySet.as_manager()`. Then `Planting.objects.with_harvest_window()`
reads like English and every caller shares one definition.

### `PlantingQuerySet.with_harvest_window()` (`apps/crops/models.py`)
Computes `window_start = planting_date + crop.maturity_days` and
`window_end = window_start + 2 days` **inside PostgreSQL**
(`F()`, `ExpressionWrapper`, `DurationField`, `Cast`). Dashboard/harvest-list
queries can then filter `window_end__gte=today` in SQL instead of loading every
planting ever recorded. The constant `HARVEST_WINDOW_EXTRA_DAYS = 2` is shared
with the Python property so SQL and Python can't disagree.

### `HarvestQuerySet.with_stock()`
Adds `annotated_sold = COALESCE(SUM(order_items.quantity), 0)` and
`annotated_remaining = quantity_harvested − annotated_sold`. Used by the order
form's harvest dropdown so each option shows "… 120 kg left".

### `OrderQuerySet.with_totals(as_of=None)`
Adds `annotated_total`, `annotated_paid`, `annotated_balance`.

**Key technique — correlated subqueries.** If you `JOIN` items *and* payments
and `SUM`, each payment row repeats once per item and the sums inflate. So
totals use two independent `Subquery(...)` expressions (one for items, one for
payments), each grouped by order. `as_of=` restricts payments to
`payment_date <= as_of` for "balance as at period end" reports.

Related: `with_outstanding_balance()` (balance > 0) and
`with_outstanding_balance_as_of(date)`.

### The "annotated or compute" property pattern

```python
@property
def total_amount(self):
    if hasattr(self, "annotated_total"):    # came from with_totals(): free
        return self.annotated_total
    ... sum item.line_total in Python ...    # fallback: a single order
```
Templates just use `order.total_amount`; list pages use `with_totals()` for one
query, detail pages fall back to Python. Same idea in `Harvest.sold_quantity`
and `remaining_quantity`.

### `line_total_expression()`
One definition of "quantity × unit_price rounded to a whole shilling", used by
order totals, reports and dashboard, and mirrored in Python by
`OrderItem.line_total` via `round_tsh`. They always agree.

## 7. Query performance vocabulary

| Term | Meaning | Where |
|---|---|---|
| **N+1 queries** | 1 query for a list + 1 per row for a relation | what `select_related`/`prefetch_related` prevent |
| `select_related` | SQL JOIN for FK/one-to-one | `Order.objects.select_related("customer")` |
| `prefetch_related` | second query, joined in Python | `Prefetch("items", queryset=...)` |
| `annotate` / `aggregate` | per-row vs whole-set computed values | totals, reports |
| `F()` | refer to a column inside the DB expression | `F("quantity") * F("unit_price")` |
| `.iterator(chunk_size=n)` | stream rows without caching them all | CSV exports |
| `exists()` | cheap "any rows?" test | deletion blocks |

Why obsess? Neon is **remote**: each query is a network round-trip (tens of ms).
Fewer queries = faster pages and a cheaper database bill.

## 8. Money and numbers: use `Decimal`, never `float`

`DecimalField` + Python `Decimal` avoid binary floating-point surprises
(`0.1 + 0.2 != 0.3`). Quantities are 2 decimal places; currency is rounded to
whole shillings. All rounding is centralised in `apps/sales/money.py` (`05`).

## 9. Migrations in this project

| App | Migrations (headline) |
|---|---|
| `crops` | 0001 initial · 0002 maturity/unit choices · 0003 `harvest_complete` · 0004 maturity validators · **0005** `abandoned`, case-insensitive unique indexes, check constraint |
| `harvests` | 0001 · 0002 unit + PROTECT planting |
| `customers` | 0001 |
| `sales` | 0001 · 0002 harvest link + protect payments · 0003 `payment_due_date` · 0004 `FinancialAuditLog` · 0005 unit-price validator |
| `notifications` | 0001 · 0002 `NotificationOptOut` |
| `accounts` | **0001 data migration** (`RunPython`) — see `07` |
| `testing` | 0001, 0002 (0002's name shows it removed old order-related models — leftover) |

**Habits:**
1. Review every generated migration; use `sqlmigrate app 000X` to see the SQL.
2. Schema ≠ data: `RunPython` data migrations don't appear in `sqlmigrate`; read the Python.
3. Deploying code does **not** migrate production. See `14` for the incident that
   taught this.
4. Adding a unique/check constraint can **fail** if existing data violates it:
   check data first.
5. A `RunPython` with `noop` reverse is *not* really reversible in business terms.

## 10. Django admin

`apps/*/admin.py` register models for `/admin/` (superuser/staff only). Admin
edits **bypass** the app's guard rails (overpayment checks, stock checks, audit
entries, emails). Treat admin as a developer tool, not a daily-use editor
(`16`).
