# 01 — The Big Picture and the Life of a Request

## 1. The web in one paragraph (the concept)

A website is a conversation: the **browser** sends an HTTP **request** ("GET
/sales/"), a **server** runs code, and the server sends back a **response**
(usually HTML). Everything else (databases, logins, forms, CSS) exists to make
that one exchange useful and safe.

There are two broad styles:

| Style | Who builds the page? | Typical tools |
|---|---|---|
| **Server-rendered** (this project) | The server builds finished HTML and sends it | Django templates |
| **Single-page app (SPA)** | The browser builds the page from JSON sent by an API | React/Vue + a JSON API |

**Decision:** Farm System is server-rendered. Reasons (from the README and the code):
simplicity, easy maintenance by one developer, fast first load on slow mobile
data, no second codebase. A JS framework was explicitly deferred "unless a clear
requirement justifies the added complexity".

## 2. Django's pattern: "MTV"

Django organises code as **Model – Template – View** (a cousin of MVC):

| Letter | Job | In this project |
|---|---|---|
| **M**odel | Describes data and talks to the database | `apps/*/models.py` |
| **T**emplate | HTML with placeholders | `templates/**` |
| **V**iew | Receives the request, decides what to do, returns a response | `apps/*/views.py` |

Glue pieces: **URLconf** (`urls.py`: which view handles which address),
**forms** (`forms.py`: validate user input), **middleware** (code that wraps
every request), **settings** (`config/settings.py`).

## 3. The life of a request, step by step

```
Browser
  │  POST /sales/orders/12/payments/new/
  ▼
Vercel (serverless function runs Django via config/wsgi.py)
  ▼
Middleware chain (security → session → common → CSRF → auth → messages → clickjacking)
  ▼
config/urls.py  ── "sales/" prefix ──►  apps/sales/urls.py  ── name "payment-create"
  ▼
View class PaymentCreateView (apps/sales/views.py)
  │  1. PermissionRequiredMixin: is this user allowed?       (apps/accounts roles)
  │  2. dispatch(): look up the order (404 if missing)
  │  3. PaymentForm: validate amount/date                    (apps/sales/forms.py)
  │  4. transaction.atomic(): lock order row, re-check balance, save payment,
  │     write audit row                                      (models + audit.py)
  ▼
Response: redirect (302) to the order page
  ▼
Browser follows redirect → GET /sales/orders/12/
  ▼
OrderDetailView → queries (select_related/prefetch) → template sales/order_detail.html
  → extends base/base.html (navbar, sidebar, flash message "Payment recorded")
  ▼
HTML back to the browser; CSS/JS fetched from /static/
```

Important ideas hidden in that picture:

* **Post/Redirect/Get (PRG):** after a successful POST the server *redirects*
  instead of rendering. Otherwise pressing F5 would resubmit the payment. Every
  create/update/delete view here redirects on success.
* **Flash messages** (`django.contrib.messages`): the view stores "Payment
  recorded" before redirecting; the *next* page shows it once. See
  `templates/base/base.html` (`<ul class="messages">`).
* **CSRF protection:** every POST form contains `{% csrf_token %}`; the CSRF
  middleware rejects POSTs without a matching token. This stops other websites
  from making your logged-in browser submit forms. Custom 403 page:
  `templates/403_csrf.html`.

## 4. The three non-request entry points

Not everything starts with a browser click:

1. **Vercel Cron** calls `GET /dashboard/cron/daily-digest/` once a day
   (`vercel.json`, schedule `0 4 * * *` = 04:00 UTC = 07:00 in Dar es Salaam). The
   view checks a shared secret and runs the notification pipeline.
2. **Management commands** run from a terminal:
   `setup_roles` (sync permission groups) and `send_reminders` (preview or send
   notifications).
3. **Dashboard polling:** an open dashboard tab quietly re-requests
   `/dashboard/panels/` every ~60 s (see `10`).

## 5. How the codebase is sliced

The project follows "one Django app per business area":

```
accounts   login, profiles, user management, role definitions
crops      Field, Crop, Planting (+ Crop Timeline "field board")
harvests   Harvest records
customers  Customer records
sales      Order, OrderItem, Payment, FinancialAuditLog, reports, CSV, stock rules
dashboard  Read-only summaries (no models of its own)
notifications  Email queue, opt-outs, unsubscribe, preferences API
testing    Demo/scratch endpoints (not a farm feature; see 16)
```

Dependency direction (arrows = "imports from"):

```
sales ──► harvests ──► crops
sales ──► customers
dashboard ──► crops, sales
notifications ──► dashboard, sales
accounts   (standalone; others use its permission mixins)
```

Keeping this one-directional avoids circular imports. When a model must point
at a model in an app that imports *it*, Django lets you use a string reference
(`"crops.Planting"`, `"customers.Customer"`), as `Harvest.planting` and
`Order.customer` do.

## 6. The six design principles that explain most decisions

1. **Store facts, calculate results.** We store planting dates, harvests,
   order lines and payments. We *calculate* harvest windows, order totals,
   balances, stock remaining. Derived values are never copied into columns
   (`README.md` "Core Design Philosophy"). Benefit: no stale duplicates.
   Cost: queries must aggregate efficiently (see `04`).
2. **The server is the security boundary.** Hiding a sidebar link is cosmetic;
   every view re-checks permissions (`07`).
3. **History is sacred.** Records that others depend on are *protected* from
   deletion (`on_delete=PROTECT`, blocked-delete pages), units are
   *snapshotted* on harvests and order items, and money changes leave an
   immutable audit trail (`09`).
4. **Check in three places.** Forms give friendly messages, models guard their
   own invariants, the database enforces the last-resort constraints (`06`).
5. **Two people can click at once.** Anything that reads a number and then
   writes based on it (stock, balances) takes a database lock (`08`).
6. **Serverless realities.** No long-lived connections or background threads:
   hence polling instead of WebSockets, a daily cron instead of a worker, and a
   queue table with retries for emails (`11`, `14`).

## 7. Reading the code: a suggested order

1. `config/urls.py` → each app's `urls.py` (the table of contents).
2. `apps/crops/models.py`, `apps/harvests/models.py`, `apps/sales/models.py`
   (the nouns).
3. `apps/sales/views.py` (`OrderFormsetViewMixin._save_order` is the most
   instructive 60 lines in the project).
4. `apps/accounts/roles.py` (who can do what).
5. `apps/dashboard/services.py` and `apps/notifications/services.py` (the
   "read-only brain" and the "email machine").
