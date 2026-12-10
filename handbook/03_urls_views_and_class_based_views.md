# 03 — URLs, Views, and Class-Based Views

## 1. Routing (concept → Django)

**Routing** = mapping a URL path to code. Django uses a **URLconf**: a list of
`path(pattern, handler, name=…)`.

`config/urls.py` is the root table. It delegates by prefix:

| Prefix | Included table |
|---|---|
| `/admin/` | Django admin |
| `/` | redirect → `dashboard:dashboard` |
| `/sales/` | `apps/sales/urls.py` |
| `/crops/` | `apps/crops/urls.py` |
| `/customers/` | `apps/customers/urls.py` |
| `/harvests/` | `apps/harvests/urls.py` |
| `/accounts/` | `apps/accounts/urls.py` |
| `/dashboard/` | `apps/dashboard/urls.py` |
| `/notifications/` | `apps/notifications/urls.py` |
| `/testing/` | `apps/testing/urls.py` (demo; see `16`) |

### Namespaces and `reverse`

Each app sets `app_name = "sales"` so route names are namespaced:
`sales:order-detail`. In Python use `reverse("sales:order-detail", kwargs={"pk": 5})`;
in templates `{% url 'sales:order-detail' order.pk %}`. **Never hard-code paths.**
Rename a URL once, and every link follows.

### Path converters

`<int:pk>` captures an integer and passes it as `pk`. Examples:
`orders/<int:pk>/payments/<int:payment_pk>/edit/`.

### Ordering matters

In `apps/sales/urls.py` the `export/*.csv` routes are listed *before* others
so they can never be swallowed by a more general pattern. Keep specific
routes above generic ones.

### Trailing slash caveat

`dashboard/cron/daily-digest/` must match `vercel.json` **exactly**. Vercel Cron
does not follow redirects, and Django's `APPEND_SLASH` would answer a
slash-less URL with a redirect, so the cron would "fail".

## 2. What is a view?

A view is any callable that takes a `request` and returns a `response`.
Two styles exist:

* **Function-based views (FBV)**: plain functions. Used for small one-purpose
  endpoints: `user_toggle_active`, `notifications.views.unsubscribe`, the
  `testing` demos.
* **Class-based views (CBV)**: classes with ready-made behaviour you customise.
  Used for almost everything. **Decision:** Django's generic CBVs
  (`ListView`, `DetailView`, `CreateView`, `UpdateView`, `DeleteView`,
  `TemplateView`) remove huge amounts of repetitive code for CRUD pages.

### The generic views in one table

| View | Does | You usually set |
|---|---|---|
| `ListView` | Query many rows → template, with pagination | `model`/`get_queryset`, `template_name`, `paginate_by`, `context_object_name` |
| `DetailView` | One row by `pk` | `get_queryset` (add `select_related`/`prefetch_related`) |
| `CreateView` / `UpdateView` | Show form (GET), validate+save (POST) | `form_class`, `success_url`, `success_message` |
| `DeleteView` | Confirmation page (GET), delete (POST) | `success_url`, template |
| `TemplateView` | Render a template with context | `get_context_data` |
| `View` | Raw handlers `get()`, `post()` | for tiny actions like "mark complete" |

### Hook methods you will see over and over

* `get_queryset()`: *which rows*. This is where performance and security
  filtering live (e.g. `PaymentDeleteView` restricts payments to the order in
  the URL so you cannot delete payment 9 via order 3's URL).
* `get_context_data()`: *extra variables for the template*.
* `get_form_kwargs()`: *extra arguments to the form* (e.g. `order=` to
  `PaymentForm`, `request_user=` to the account forms).
* `form_valid(form)`: *what to do when validation passes* (override to wrap
  in a transaction, write audit rows, add messages).
* `dispatch()`: *runs before get/post*. Used for early checks/redirects.
* `get_success_url()`: *where to redirect*.

## 3. Mixins: reusable behaviour by multiple inheritance

A **mixin** is a small class that adds one behaviour and is combined with a
base view. Python resolves method calls left-to-right across the base
classes (the *MRO*), so order matters: put mixins **before** the Django view.

```python
class PaymentCreateView(PermissionRequiredMixin, CreateView): ...
class OrderCreateView(PermissionRequiredMixin, OrderFormsetViewMixin, CreateView): ...
class OrderDeleteView(PermissionRequiredMixin, ProtectedDeleteMixin, DeleteView): ...
```

Mixins used in this project:

| Mixin | Origin | Purpose |
|---|---|---|
| `LoginRequiredMixin` | Django | Anonymous → redirect to login |
| `PermissionRequiredMixin` | Django | Needs **all** permissions in `permission_required`. Anonymous → login redirect; logged-in but unauthorised → **403** |
| `SuccessMessageMixin` | Django | Flash `success_message` after a valid form |
| `AccountAdministratorRequiredMixin` | `apps/accounts/permissions.py` | Only account administrators |
| `ApplicationRoleRequiredMixin` | same | Must hold a recognised role (dashboard, crop timeline) |
| `OrderFormsetViewMixin` | `apps/sales/views.py` | Order + line-item formset saved atomically |
| `ProtectedDeleteMixin` | `config/view_mixins.py` | Friendly, safe deletes |

### `ProtectedDeleteMixin` in detail (`config/view_mixins.py`)

Goal: never delete something business history depends on, and explain *why*.

1. Each concrete view defines `is_deletion_blocked()` (e.g. `Crop`: has plantings
   or order items; `Customer`: has orders; `Planting`: has harvests;
   `Harvest`: referenced by an order item; `Order`: has payments).
2. `get_context_data` exposes `delete_blocked` + `blocked_message` so the
   confirmation template can show an explanation instead of a Delete button.
3. `form_valid` (the POST) re-checks; if blocked → re-render with **HTTP 409
   Conflict** (semantically "this conflicts with the current state").
4. As a final safety net, it catches Django's `ProtectedError` (raised when a
   database foreign key marked `PROTECT` stops the delete), covering the case
   where something changed between the check and the delete.

Two layers (app check + database `PROTECT`) is a repeated theme: *the friendly
check explains; the database guarantees.*

## 4. Patterns worth recognising

### a) Permission first, then data (anti-enumeration)

```python
def dispatch(self, request, *args, **kwargs):
    if not self.has_permission():
        return super().dispatch(...)          # let the mixin deny (403/login)
    self.order = get_object_or_404(Order..., pk=kwargs["pk"])
    ...
```
An unauthorised user always sees the same denial and never learns whether
order #57 exists.

### b) The URL decides the parent, not the form

`PaymentForm` has no `order` field; `PaymentCreateView` takes it from the URL and
`form.instance.order_id = self.order.pk`. A tampered form post cannot attach a
payment to another order. Same for `HarvestCreateView` (`planting_pk` in URL).

### c) Filter forms validate GET parameters

`OrderListView`, `PaymentRegisterView`, `FinancialAuditView` build a Django
`Form` from `request.GET` (`OrderFilterForm`, …). Invalid input produces an
empty result instead of an error or an SQL surprise. `FieldBoardView` returns
**400** for unsupported `weeks/crop/q/view` values.

### d) Querysets decide performance

`select_related("customer")` joins single-valued relations in one query;
`prefetch_related(Prefetch("items", queryset=...))` fetches many-valued
relations in a second query. Without them, a page of 25 orders could run
hundreds of queries (the "N+1 problem") and Neon is a *network hop* away, so
each query costs real time. See `04` for the aggregate-in-the-database variants.

### e) Pagination

`paginate_by = 25` in list views; `templates/base/pagination.html` renders
Prev/Next. List views build `pagination_query` (current GET params minus
`page`) so filters survive paging. ⚠️ The partial reads a variable named
`querystring`, so templates must pass it with `{% include … with querystring=… %}`
(check the list template when touching pagination).

### f) JSON and streaming responses

* `NotificationPreferencesView` and the cron view return `JsonResponse`.
* CSV exports return `StreamingHttpResponse` fed by a generator: rows are
  produced and sent one at a time (`iterator(chunk_size=…)`), so memory stays
  small. A tiny `_CSVBuffer` object lets `csv.writer` return each line instead
  of storing it. UTF-8 **BOM** (`\ufeff`) is emitted first so Excel opens
  Swahili/Unicode text correctly.
* `DashboardPanelsView` returns hand-rendered HTML with an **ETag** and answers
  `304 Not Modified` when nothing changed (see `10`).

### g) CSV formula-injection defence

`_safe_csv_row` prefixes any text starting with `= + - @` (or tab/CR/LF) with a
single quote. A malicious customer name like `=HYPERLINK(...)` therefore cannot
execute when opened in a spreadsheet. Numeric values are untouched.

### h) Inheriting a view to reuse its logic

`OrderExportView(OrderListView)`, `PaymentRegisterExportView(PaymentRegisterView)`,
`SalesReportExportView(SalesReportView)`: exports **reuse the exact same
filters and querysets** as the pages, so a CSV can never disagree with the
screen. Only `get()` is replaced.

## 5. Per-app view catalogue

| App | Views |
|---|---|
| `accounts` | `AccountLoginView`, `AccountLogoutView` (POST only), `ProfileUpdateView`, `UserListView`, `UserCreateView`, `UserUpdateView`, `user_toggle_active` |
| `crops` | `CropsOverviewView`, `FieldBoardView` (Crop Timeline), Crop/Field list·detail·create·update·delete, Planting list·detail·create·update·delete, `PlantingCompleteView`, `PlantingAbandonView` |
| `harvests` | `HarvestListView`, `HarvestCreateView` (from a planting), `HarvestUpdateView`, `HarvestDeleteView` |
| `customers` | list, detail (with order history), create, update, delete |
| `sales` | `OrderListView`, `OrderDetailView`, create/update/delete, `PaymentCreate/Update/DeleteView`, `PaymentRegisterView`, `SalesReportView`, `FinancialAuditView`, 3 CSV export views |
| `dashboard` | `DashboardView`, `DashboardPanelsView`, `DailyDigestCronView` |
| `notifications` | `NotificationPreferencesView` (GET/POST JSON), `unsubscribe` |

## 6. State-changing actions are POST-only

"Mark complete", "Mark failed/abandoned", "Toggle active", and logout are POST
(`View.post`, `@require_POST`, `http_method_names=["post",…]`). A GET must
never change data: links can be pre-fetched by browsers or mail scanners, and
GET isn't CSRF-protected. Confirmation pages (GET) show a form whose POST
performs the action.
