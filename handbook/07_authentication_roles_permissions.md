# 07 — Authentication, Roles and Permissions

## 1. Concepts

* **Authentication (authN):** *who are you?* (login, sessions)
* **Authorization (authZ):** *what may you do?* (permissions)
* **Session:** after login, the server stores your identity server-side and
  gives the browser an opaque cookie. `SessionMiddleware` +
  `AuthenticationMiddleware` turn that cookie back into `request.user`.
* **RBAC (role-based access control):** permissions are granted to *roles*, and
  people are assigned roles. Easier to reason about than per-person rules.

## 2. What Django provides (and the project reuses)

| Django piece | Use here |
|---|---|
| `User` model | Built-in; **no custom user model**, no public sign-up |
| `Permission` | Auto-created per model: `app.view_x`, `add_x`, `change_x`, `delete_x` |
| `Group` | **Each Group is one application role** |
| `user.has_perm("sales.view_payment")` / `has_perms([...])` | The permission test (superusers always pass) |
| `PermissionRequiredMixin`, `LoginRequiredMixin` | Enforce in class-based views |
| `{{ perms.sales.view_order }}` in templates | Show/hide UI |
| Password hashing + validators | Built in (4 validators enabled) |

Login/logout: `AccountLoginView` (`redirect_authenticated_user=True`),
`AccountLogoutView` (**POST only**, CSRF-protected). Inactive users cannot sign in.

## 3. The five roles (`apps/accounts/roles.py`)

`roles.py` is the **single source of truth**. It builds permission lists
programmatically (`model_permissions(app, models, actions)`).

| Role | Can do |
|---|---|
| **Administrator** | Everything operational (view/add/change/delete on crops, fields, plantings, harvests, customers, orders, order items, payments) + view/add/change **users** + `sales.view_sales_audit` |
| **Farm Manager** | Full control of crops, fields, plantings, harvests. **No** customers/sales/payments/audit |
| **Harvest Manager** | View crops/fields/plantings; view/add/change harvests (no delete) |
| **Sales Manager** | View production + harvests; customers & orders & items: view/add/change; **payments: view/add/change/delete**; sees audit history |
| **Staff** | Read-only on everything operational **except** payments (`sales.view_payment` excluded) |

Notes:
* "Administrator" is a **group**, not Django's `is_superuser`/`is_staff`. A
  group membership alone does **not** grant `/admin/` access.
* Superuser = the "break-glass" Django account (shown in the navbar as
  "Django superuser").
* Users intended to have **exactly one** role (`groups.set((role,))`).
* Delete of users is not granted (no `delete_user`) — deactivate instead.

## 4. Getting roles into the database

Groups and their permissions are *data*, so they must be created in each
database:

1. `python manage.py migrate` (creates the permissions for every model).
2. `python manage.py setup_roles` — **idempotent**: `get_or_create` each Group,
   then `group.permissions.set(...)` to match `ROLE_PERMISSIONS` exactly. It fails
   with a clear error if a needed permission doesn't exist yet (migrations not
   applied). Re-run it whenever `roles.py` changes.
3. `accounts/migrations/0001_sync_sales_role_access.py` is a **data migration**
   that corrected an already-deployed database: it granted the new audit
   permission to Administrator and **removed** customer/sales permissions from
   Farm Manager. It depends on `sales.0004_financialauditlog`; its reverse is
   `noop` (not a true rollback). Production scripts for checking roles are in
   `docs/maintenance/production-role-permissions/` (`sync_`, `verify_`, `check_production_db.py`).

## 5. Enforcement points (defence in depth)

```
Browser hides link (sidebar.html: {% if perms.… %})      ← cosmetic only
View mixin  permission_required = (...)                   ← the real gate
Object-level checks (e.g. payment must belong to order)   ← queryset scoping
Business guards (can_manage_user, last-admin, etc.)       ← account safety
Database constraints                                      ← last resort
```

**Every view lists the full set of permissions it needs**, including *related*
data it displays. E.g. `OrderDetailView` requires order, orderitem, customer,
crop and harvest `view` permissions because the page shows all of them. That is
why `Staff` gets orders but not payment info: the template/report code checks
`has_perm("sales.view_payment")` before showing payment numbers, and
`OrderListView` omits `with_totals()` (and the filter) for those users.

`PermissionRequiredMixin` semantics: anonymous → redirect to login; authenticated
but missing a permission → **403** (friendly page `templates/403.html`).

### Role helpers (`apps/accounts/permissions.py`)

* `get_role_names(user)` → frozenset of recognised group names, **cached on the
  user object** (`_application_role_names`) for the request. Call
  `clear_role_cache(user)` if you change groups and re-check the same object.
* `has_application_role(user)` → superuser or has any role.
* `is_account_administrator(user)` → superuser or Administrator.
* Mixins: `ApplicationRoleRequiredMixin` (dashboard, Crop Timeline),
  `AccountAdministratorRequiredMixin` (user management).

### Navigation

`templates/base/sidebar.html` builds sections from `perms.*` (a link appears only
when *all* the view's permissions are held, e.g. Payment Register needs
`view_payment`, `view_order`, `view_customer`). `aria-current="page"` marks the
active link using `request.resolver_match`.

## 6. Account management safeguards (`apps/accounts/views.py`)

| Rule | Implementation |
|---|---|
| Only account administrators manage users | `AccountAdministratorRequiredMixin` |
| Only a **superuser** can assign/see the Administrator role | `request_user` is passed to forms, which filter the role queryset |
| You can't edit/deactivate **yourself** via these screens | `can_manage_user()`, explicit checks |
| A non-superuser Administrator can't touch superusers or other Administrators | `can_manage_user()` |
| There must always be **≥ 1 active trusted admin** (active superuser or Administrator) | `active_trusted_administrator_count()` checked on edit and toggle |
| Race-safe | `transaction.atomic()` + `select_for_update()` on all users before checks |
| New accounts start **inactive** until ticked | `UserCreateForm.is_active` default False |
| Email unique (case-insensitive), username unique ignoring case | form mixins |
| Toggle active is POST-only | `@require_POST` |

Profile self-service (`ProfileUpdateView`): users can change only first name,
last name, email (`ProfileForm`).

## 7. Security features checklist (what exists)

* ✅ CSRF tokens on all POST forms; custom 403 CSRF page.
* ✅ Password validators (similarity, min length, common, numeric).
* ✅ Logout via POST.
* ✅ Cron endpoint secret compared in constant time (`hmac.compare_digest`).
* ✅ Unsubscribe links are **signed tokens** (`django.core.signing`) with a salt.
* ✅ CSV formula-injection guard.
* ✅ `DEBUG=False` by default; generic 500 page that shows no details.
* ✅ Permission check before object lookup (no ID enumeration).

**Not present (see `16`):** password change/reset flow for users, login rate
limiting, `SECURE_*`/secure-cookie settings, email verification for changed
addresses.

## 8. Adding or changing a role

1. Edit `ROLE_PERMISSIONS` (and `ROLE_NAMES` for a new role) in `roles.py`.
2. Run `setup_roles` locally; run tests (`apps/accounts/tests.py`).
3. If production already has the groups, a code deploy is not enough: run
   `setup_roles` against production (via `prod_manage.py`) or ship a data
   migration, then verify with the `verify_production_roles.py` script.
4. Update sidebar/template checks to match, and the permission lists in affected
   views.
