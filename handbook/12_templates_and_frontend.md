# 12 — Templates and the Frontend

## 1. Concept: server-side templating

A **template** is HTML with placeholders and a few logic tags. The view hands it
a **context** (a dictionary); the template engine produces the final HTML.
Django's template language (DTL) is intentionally limited: it can loop and
branch, but business logic belongs in Python (views/models/services).

Syntax cheat-sheet:

| Syntax | Meaning |
|---|---|
| `{{ order.total_amount }}` | Insert a value (auto-**escaped** to prevent XSS) |
| `{{ value\|date:"j F Y" }}` | Apply a filter |
| `{% if perms.sales.view_order %}…{% endif %}` | Branch |
| `{% for x in xs %}…{% empty %}…{% endfor %}` | Loop |
| `{% url 'sales:order-detail' o.pk %}` | Build a URL from a route name |
| `{% csrf_token %}` | Hidden CSRF input (required in POST forms) |
| `{% load static %}` / `{% static 'css/x.css' %}` | Static file URL |
| `{% extends "base/base.html" %}` + `{% block content %}` | Inheritance |
| `{% include "base/icon.html" with icon="logout" %}` | Reusable fragment |

**Auto-escaping** matters for safety: `<script>` in a customer name is displayed
as text, never executed. (Plain-text emails are the exception — see `16`.)

## 2. Template inheritance: one shell, many pages

`templates/base/base.html` is the shell. Every page does
`{% extends "base/base.html" %}` and fills blocks:

| Block | Purpose |
|---|---|
| `title` | `<title>` text |
| `extra_css` | page-specific stylesheet (dashboard, field board, financial audit, sales reports) |
| `content` | the page body |
| `extra_js` | page-specific script (dashboard polling) |

The shell includes: favicon links, **`prefs-init.js` (blocking, in `<head>`)**,
font preloads, shared styles (`base/styles.html`), the **navbar**, the
**sidebar** (authenticated only), flash messages, the footer, the
**preferences dropdown**, and deferred scripts `shell.js`, `prefs.js`,
`tables.js`.

### Partials in `templates/base/`

| File | What |
|---|---|
| `navbar.html` | Brand, Preferences button (hidden until JS works), user avatar/name/role, POST logout form |
| `sidebar.html` | Permission-filtered navigation, active-link highlighting |
| `footer.html` | Footer |
| `icon.html` | `<span class="material-symbols-outlined">name</span>` (the alias `harvest` → `agriculture`) |
| `pagination.html` | Prev/Next with page count (param `label`, `querystring`) |
| `prefs_dialog.html` | The Preferences dropdown markup |
| `styles.html` | Every shared `<link rel=stylesheet>` + one cache-busting version |

## 3. Template folders

```
templates/
  base/            shell + partials
  accounts/        login, profile, user_list, user_form
  crops/           crop_*, field_*, planting_*, field_board, overview
  harvests/        harvest_list, harvest_form, harvest_confirm_delete
  customers/       customer_*
  sales/           order_*, payment_*, payment_register, report, financial_audit, partials/audit_values
  dashboard/       dashboard.html, _panels.html   (leading _ = "partial, not a page")
  notifications/   unsubscribe.html, emails/*.txt (plain-text emails)
  testing/         demo pages (see 16)
  400/403/403_csrf/404/500.html     standalone error pages
  name_form.html   demo form (see 16)
```

Naming convention: `<model>_list.html`, `_detail`, `_form`, `_confirm_delete`
(Django's generic views look for exactly these names).

## 4. Where permissions show up in templates

`{% if perms.app.codename %}` uses the **same permissions** as the views.
Rules:

1. A link/button appears only if the user could use it (no "greyed-out
   mystery"; "no empty action columns for users who can't act" was an explicit
   UX decision in `observations.md`).
2. **Hiding is cosmetic.** The view is the real check (`07`).
3. Payment data is wrapped in `perms.sales.view_payment`.

## 5. Flash messages

`{% if messages %}<ul class="messages" aria-live="polite">…` — each
`message.tags` becomes a CSS class (`success`, `error`, `warning`, `info`),
styled in `feedback.css`. `aria-live` makes screen readers announce them.

## 6. Forms in templates

`{{ form.as_p }}` plus `{% csrf_token %}`; formsets render a management form and
loop children inside `<fieldset><legend>Item N</legend>`. Date inputs are
`type="date"` (native pickers, mobile-friendly). Error pages: invalid forms
re-render with errors. Delete confirmation pages show `delete_blocked` messaging
from `ProtectedDeleteMixin`.

## 7. The standalone error pages

`400.html`, `403.html`, `403_csrf.html`, `404.html`, `500.html` are **standalone**
(they don't extend the shell) because the shell itself needs a working database
and context processors — exactly what may be broken when a 500 happens. They
show friendly text, a link home, and **never echo user input or exception
details** (tested in `config/tests.py`).

## 8. Why no JavaScript framework?

* One developer, one codebase, one deployment.
* Pages are mostly forms, tables and summaries — a natural fit for HTML.
* **Progressive enhancement:** without JavaScript the site still works (light
  theme, scrolling tables, Preferences button hidden). JS only *adds*:
  theme/list preferences, mobile drawer, card tables, polling, email toggles.
* Faster on slow mobile data (no large bundle).
Reconsider only if a feature genuinely needs rich client interactivity.

## 9. The JavaScript files (`static/js/`)

| File | Loaded | Does |
|---|---|---|
| `prefs-init.js` | `<head>`, **blocking** | Reads `localStorage` (`farm.theme`, `farm.lists`), sets `data-theme` and class `stack-tables` on `<html>` **before first paint** (prevents a white flash for dark-mode users); exposes `window.FarmPrefs` (`get/set/reset/apply`); follows OS dark-mode and screen-size changes |
| `prefs.js` | deferred | Preferences dropdown: open/close (Esc, click outside, focus return), radio → `FarmPrefs.set`, reset, **email toggles** via `fetch` JSON API (switch rows built with `createElement`/`textContent`, never `innerHTML`) |
| `shell.js` | deferred | Mobile nav drawer: toggles `body.nav-open`, `aria-expanded`, and **`inert`** on the sidebar when closed so hidden links aren't keyboard-focusable; Esc closes; closes on link click; auto-closes when widening ≥ 801 px |
| `tables.js` | deferred | Copies `<th>` text into each cell's `data-label`, marks first cell/"Actions" cell, sets ARIA table roles (needed because `display:block` strips table semantics in cards mode) |
| `dashboard.js` | dashboard only | Polling (see `10`) |
| `password-toggle.js` | login/user forms | ⚠️ show/hide password (not read in detail) |
| `sales-report-period.js` | reports/lists | ⚠️ show custom date fields for "Custom" (not read in detail) |

**Style of JS:** plain ES5/ES2017 in IIFEs (no globals except `FarmPrefs`), no
build tooling, defensive `try/catch` around `localStorage` (can be blocked), and
graceful handling when elements are missing.

### Caching and versions

Static URLs carry `?v=…` (e.g. `prefs.js?v=20261209-3`). **When you change a
CSS/JS file, bump its version** (CSS: the single `v` in `base/styles.html`;
JS: the `?v=` where it's linked) or browsers may keep serving the old file.

## 10. Accessibility choices (visible in the code)

* Semantic landmarks: `header`, `aside`/`nav aria-label`, `main`.
* `aria-current="page"` on active nav item; `aria-expanded`/`aria-controls` on toggles.
* `aria-live` for flash messages and the dashboard status line.
* `aria-hidden="true"` on decorative icons.
* Focus rings, 44 px touch targets (`--tap`), WCAG-AA-checked colour pairs.
* `inert` for the closed mobile drawer.
* Full sentences for screen readers on timeline items (`accessible_label`).

## 11. Common recipes

**New page:** add view + URL name; template that extends `base/base.html`; add a
sidebar entry guarded by `perms`; add a test.

**New reusable fragment:** put it in `templates/base/` and `{% include %}`;
document its parameters in a comment at the top (as `pagination.html` does).

**Page-only CSS/JS:** create `static/css/pages/foo.css`, link it in
`{% block extra_css %}` with a version query string.
