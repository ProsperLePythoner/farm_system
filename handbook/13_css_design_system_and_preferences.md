# 13 — CSS Design System, Themes and Display Preferences

## 1. Concept: a design system with "tokens"

A **design system** is a small set of reusable decisions (colours, spacing,
radii, fonts) applied everywhere, so pages look consistent and can be restyled
in one place. **Design tokens** are those decisions stored as **CSS custom
properties** (variables): `--color-primary`, `--radius-card`, `--space-4`.

## 2. No build step — on purpose

All CSS is hand-written in `static/css/`. No Sass, no bundler, no Tailwind
(Tailwind was tried and removed; its pip packages remain in `requirements.txt`
as harmless leftovers). Reasons: nothing to compile, easy to debug in dev-tools,
fewer moving parts for a solo maintainer, files served as-is.

## 3. File layout (cascade order matters)

`templates/base/styles.html` links these in this exact order:

```
css/base/tokens.css          ← ALL raw values (light + dark). Only file with raw colours.
css/base/base.css            ← @font-face, reset, typography, focus ring, icon class, helpers
css/layout/shell.css         ← navbar, sidebar / mobile drawer, main area, footer, page header
css/components/buttons.css   ← .button + variants, .icon-button, .action-links
css/components/cards.css     ← <section>/.card, <dl>, .auth-card
css/components/tables.css    ← table AND "cards" presentation of tables
css/components/forms.css     ← .form-card, inputs, errors, fieldsets, .form-actions
css/components/feedback.css  ← flash messages, badges, empty states
css/components/navigation.css← filter tabs, pagination
css/components/preferences.css← preferences dropdown, segmented control, switches
css/pages/*.css              ← loaded ONLY by the page that needs it:
                               dashboard, field-board, financial-audit, sales-reports
```

Rule of thumb: **reusable → `components/`; one page → `pages/`.**

## 4. Tokens (`tokens.css`)

Groups: brand, surfaces, text/ink, form controls, buttons, navigation shell,
**status colours** (growing/open/missed/recorded), **status chips**,
**planting status** variables, feedback messages (success/error/warning/info),
dashboard/timeline helpers, shape & depth (radii, shadows), typography, spacing
(`--space-1…6`), touch target `--tap: 2.75rem` (44 px).

### The golden rules
1. **Never write a raw colour outside `tokens.css`.** Use `var(--color-…)`.
2. To add a theme-aware colour, define it in **both** `:root { … }` (light)
   **and** `:root[data-theme="dark"] { … }`.
3. Dark mode overrides **colours only**; geometry and type are inherited.
4. Colour pairs were checked against **WCAG 2.2 AA** (4.5:1 text, 3:1 for large
   text/borders/focus). Keep that when adding colours.
5. In dark mode shadows are nearly invisible, so `--shadow-card` becomes a hairline
   border (`0 0 0 1px var(--card-border)`).
6. `--card-border: transparent` in light mode keeps a border present for
   **forced-colors / high-contrast** mode.

### Specificity policy
`main section` is deliberately weak (0,0,2) so any class can override it.
Components sit at (0,1,0). Avoid IDs and `!important`.

## 5. Themes and display preferences

Two preferences, stored **in the browser** (`localStorage`), not on the account:

| Key | Values | Effect |
|---|---|---|
| `farm.theme` | `auto` (default) \| `light` \| `dark` | `auto` follows the OS `prefers-color-scheme` |
| `farm.lists` | `auto` (default) \| `table` \| `cards` | `auto` = cards when width ≤ 720 px |

Mechanism (see `12` §9): `prefs-init.js` runs **before first paint** and sets
`<html data-theme="light|dark" class="js stack-tables?">`. CSS reacts to those.
UI: navbar **Preferences** button → `prefs_dialog.html` (radio "segmented"
controls) managed by `prefs.js`; changes apply immediately (no Save button).
"Reset appearance" clears the keys.

Because it's per-browser, a person uses different settings on phone and laptop
and no database write is needed. Email preferences, by contrast, **are** saved to
the account (`11`).

Without JavaScript: light theme, normal scrolling tables.

## 6. Responsive tables → cards

Markup stays: `<div class="table-scroll"><table>…</table></div>`.

* **Table presentation:** `.table-scroll` scrolls sideways if the table is wider
  than the screen (`min-width: 36rem` on the table).
* **Cards presentation** (`html.stack-tables`): each `<tr>` becomes a small card
  with "Label — Value" lines. `tables.js` copies each `<th>` text into cells as
  `data-label`; CSS can then show it on each card line (the usual `attr(data-label)` technique; see `tables.css`). The **first column** becomes
  the card title; a column headed "Action(s)" becomes the button row; empty cells
  are marked `data-empty` so CSS can style or hide them.
* Heading text is the **single source of truth**: column hidden by a permission
  check in the template disappears from cards too, because JS reads the
  *rendered* DOM.

## 7. Layout shell and responsiveness

* Navbar (green gradient, `--navbar-bg`), sidebar left on wide screens, **drawer** on
  ≤ 800 px with a backdrop (`shell.js`).
* Breakpoints seen: 720 px (list cards), 800 px (nav drawer), 600 px (tighter
  radii).
* `clamp()` fluid headings (`--text-2xl`).
* Buttons: primary `.button`; tonal `.button-secondary`; quiet red
  `.button-danger` (row-level delete); loud `.button-danger.button-solid` **only**
  for the final "Yes, delete" confirmation; outline `.button-ghost`; compact
  `.button-small`. Links and `<button>`s share the same look and 44 px targets on
  touch screens. (UI decision: links styled as buttons for mobile.)

## 8. Fonts (self-hosted)

`static/fonts/` — **Inter** (variable WOFF2 subsets: latin, latin-ext; SIL OFL)
and **Material Symbols Outlined** (a *subset*, Apache 2.0). No Google requests at
runtime: faster, private, works offline-ish, no third-party dependency.
`base.html` `<link rel="preload" … as="font" crossorigin>` fetches them early.
Font stack falls back to Segoe UI/system-ui.

## 9. Icons: ligature font subset

Icons are written as text: `<span class="material-symbols-outlined">dashboard</span>`
(the font turns the word into a glyph via an OpenType **ligature**). The full font
is ~4 MB; `tools/subset_icons.py` shrinks it to a few KB containing only the icons
used.

**When you use a NEW icon name anywhere in a template or JS file:**

```powershell
pip install fonttools brotli
python tools/subset_icons.py
# commit static/fonts/material-symbols/material-symbols-subset.woff2 and icons.txt
```

The script scans `templates/**/*.html` and `static/js/*.js` for icon names
(`icon="name"`, spans), checks each exists in the font (typo ⇒ clear error),
pins variable axes (FILL 0, wght 400, GRAD 0, opsz 20 — must match
`font-variation-settings` in `base.css`), subsets, and verifies the output.
`tools/` is in `.vercelignore` (the 4 MB source font isn't deployed).
If an icon renders as the word instead of a picture, you forgot to regenerate.
`icon.html` aliases `harvest` → `agriculture`.

## 10. Cache busting

Browsers cache static files aggressively. Every shared stylesheet link ends with
`?v={{ v }}` where `v` is set **once** in `base/styles.html`
(`{% with v="20261210-1" %}`). **Bump it whenever any shared CSS changes.**
Page-specific CSS/JS files carry their own `?v=` values.

## 11. Recipes

**Change brand colour:** edit `--color-primary` etc. in *both* theme blocks of
`tokens.css`; bump `v`.
**New component:** new file in `components/`, link it in `styles.html`, use only tokens.
**New page style:** `pages/<page>.css` + `{% block extra_css %}`.
**New status colour:** add chip/fg/bg tokens for light **and** dark, then use them.
**Rename/replace fonts:** update `@font-face` in `base.css`, the preload links in
`base.html`, and `static/fonts/README.md`.
