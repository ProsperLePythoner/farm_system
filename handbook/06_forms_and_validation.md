# 06 — Forms and Validation

## 1. The concept: never trust the browser

Anything arriving from a browser can be missing, malformed, or malicious
(forms can be edited with dev-tools; requests can be sent without a browser).
So the server must **validate** everything. Good validation also gives people
clear, specific error messages next to the right field.

Django's **forms** package does three things: render HTML inputs, convert raw
strings to Python types (dates, decimals, model instances), and validate.

## 2. Form types used here

| Type | Meaning | Examples |
|---|---|---|
| `forms.ModelForm` | Fields generated from a model; `.save()` writes it | `CropForm`, `FieldForm`, `PlantingForm`, `HarvestForm`, `CustomerForm`, `OrderForm`, `PaymentForm`, `ProfileForm`, `UserUpdateForm` |
| `forms.Form` | Fields declared by hand; no model | the **filter forms** (`OrderFilterForm`, `SalesReportPeriodForm`, `PaymentRegisterFilterForm`, `FinancialAuditFilterForm`) |
| Inline **formset** | Many child forms edited together with their parent | `OrderItemFormSet` (order lines) |
| Django's `UserCreationForm` subclass | Password-handling for new users | `UserCreateForm` |

### The validation lifecycle (for `form.is_valid()`)

1. Each field converts + runs its validators (`required`, `max_length`,
   `MinValueValidator`, `DecimalField`…).
2. For each field `foo`, Django calls **`clean_foo()`** if you wrote it. Return
   the cleaned value or raise `ValidationError`. (Used to normalise: strip/lowercase
   emails, collapse spaces in names.)
3. Then **`clean()`** runs for rules involving *several* fields
   (e.g. "start date ≤ end date", "same name + phone").
4. For ModelForms, the **model's `clean()`** runs too.
5. `form.cleaned_data` holds the result; `form.errors` the messages.

`add_error("field", "msg")` attaches an error to a field from inside `clean()`;
`raise ValidationError("msg")` in `clean()` produces a *non-field* error shown
at the top.

## 3. Three layers of validation (why the same rule appears 2–3 times)

| Layer | Strength | Purpose | Example |
|---|---|---|---|
| **Form** | Friendly, runs first | Clear message on the right field | `PaymentForm.clean_amount_paid` ("more than outstanding balance of TSh …") |
| **Model** (`clean()`, validators) | Guards the model wherever forms are used | Business invariant | `Harvest.clean`: date ≥ planting date |
| **Database** (constraints, FKs) | Absolute; nothing bypasses it | Last resort | `Lower(name)` unique index, planting check constraint |
| **Under a lock at save time** | Handles races | Re-check what changed in the meantime | `PaymentCreateView.form_valid` re-reads the balance after locking the order |

Remember: validators on fields are **not** database constraints, and
`Model.save()` does **not** call `full_clean()`.

## 4. Reusable form mixins (`apps/accounts/forms.py`)

* `EmailNormalizationMixin.clean_email`: trim + lowercase; **reject an email
  already used by another account (case-insensitive)**. Reason: unsubscribe
  settings and notifications are per person; a shared address would let one
  person's settings affect another.
* `UsernameUniquenessMixin.clean_username`: reject usernames that differ only in
  letter case.
* `PeriodLengthMixin` (`sales/forms.py`): list it *before* `forms.Form`; after
  the form's own checks, it rejects custom periods > 5 years.

Mixin order rule: Python searches left to right, and each `clean()` should call
`super().clean()` first (they all do).

## 5. Patterns in individual forms

### `CropForm`, `FieldForm`
`clean_crop_name`/`clean_field_name` → `_tidy_name`: `" ".join(value.split())`
collapses runs of whitespace. The case-insensitive uniqueness is enforced by the
**model constraint** `Lower(...)` with `violation_error_message` so users see a
sensible message rather than a database error.

### `PlantingForm`
* Hides the `harvest_complete` checkbox on *create* (nothing to complete yet).
* On edit, if harvests exist → `crop` field `disabled = True` with help text.
* `clean()`: cannot tick "complete" when abandoned or with zero harvests; the
  planting date cannot be later than the earliest harvest.

### `HarvestForm`
Only date, quantity, notes are editable. The planting comes from the URL; the
unit is copied from the crop in the view. `clean_quantity_harvested` forbids
reducing below the quantity already sold.

### `CustomerForm`
Normalises the name, validates phone characters and length (7–15 digits), and
`clean()` detects duplicates using `canonical_phone()`.

### `OrderForm` + `OrderItemFormSet`

* `OrderForm`: customer, dates, notes (date widgets are `type="date"` for the
  browser's native date picker).
* `OrderItemForm`: harvest (custom `HarvestChoiceField` showing remaining
  stock), quantity, unit price. Its queryset is `Harvest.objects.with_stock()`.
  On save it **copies crop and unit from the harvest**.
  A *new* row with quantity/price but no harvest gets the error
  "Select a harvest for this sale item."
* `BaseOrderItemFormSet` (subclass of `BaseInlineFormSet`):
  1. Ensures **at least one non-deleted item**.
  2. Ensures **order total ≥ TSh 50**.
  3. **Cross-row stock check:** sums requested quantity per harvest across *all*
     rows (two rows may pick the same harvest) and asks `stock_problems()`,
     attaching errors to the offending rows' quantity fields.
  4. Relabels the `DELETE` checkbox "Remove this item".

#### What is a formset? (concept)
A formset is a collection of forms of the same kind. The HTML must include a
**management form** (`{{ item_formset.management_form }}`): hidden fields saying
how many forms were submitted, how many initially existed, and so on. Without it
Django raises "ManagementForm data is missing". `inlineformset_factory(Order,
OrderItem, …, extra=1, can_delete=True)` builds an inline formset (children tied
to a parent via FK); `prefix="items"` namespaces the field names.

### `PaymentForm`
Constructed with `order=` (a kwarg from the view). Computes the maximum payable
(`outstanding_balance`, plus the original amount when editing). Clean methods:
whole shillings; ≤ available balance; ≥ 50 unless it equals the remaining balance;
date not in the future. The help text shows the live maximum.

### Account forms
* `ProfileForm`: first name, last name, email only (self-service, narrow on purpose).
* `UserCreateForm`: `role` (ModelChoiceField of `Group`), `is_active` defaulting to
  **unchecked** (new accounts are inactive until an administrator activates them).
  Non-superusers cannot choose "Administrator" (queryset filtered in `__init__`).
* `UserUpdateForm`: same role restriction; `save()` replaces the user's group with
  exactly one role (`groups.set((role,))`).

### Filter forms
They are `Form`s, not `ModelForm`s, constructed from `request.GET.copy()`. The
view injects a default `period` if missing (`this_month`, or `custom` when only
dates were provided). Each validates: custom needs both dates; start ≤ end.
Customer/actor are `ModelChoiceField`s with `required=False` and an `empty_label`.

## 6. Rendering forms in templates

The templates are intentionally simple: `{{ form.as_p }}` inside
`<form method="post" class="form-card">{% csrf_token %}…`. Look and feel comes
from CSS (`forms.css`), not custom HTML per field. To customise a field's
appearance use widget `attrs` in the form class (e.g. `type="date"`,
`rows=4`, `step`, `min`, `inputmode`).

Errors re-render the same page with the user's input preserved (status 200),
which is what the test `test_invalid_crop_form_stays_on_form_and_displays_validation_errors`
asserts.

## 7. Rules of thumb for new forms

1. Take the **parent from the URL**, not from a form field.
2. Normalise in `clean_<field>`; validate relationships in `clean()`.
3. Put the invariant on the model or DB too if it must hold *everywhere*.
4. If a rule depends on shared mutable state (stock, balance) re-check it inside
   a transaction with a lock (`08`).
5. Prefer clear messages with numbers ("Only 120 kg … is left, but 150 kg was requested").
