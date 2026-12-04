# Agent Implementation Brief 003: Improve Planting Lifecycle Status UX

## 1. Objective

Improve the discoverability and usability of planting lifecycle management.

The existing implementation introduced an explicit `harvest_complete` field and supports four planting lifecycle states:

- Growing
- Ready for harvest
- Partially harvested
- Fully harvested

However, users currently have to discover the completion checkbox inside the planting edit form.

Make lifecycle information more visible and provide a more convenient way for authorized users to mark harvesting as complete.

## 2. Mandatory instructions

Before proceeding, read and follow `docs/agent/README.md`.

Also inspect the implementation introduced in the previous planting lifecycle task. Understand its existing business rules, permissions, and tests before making changes.

## 3. Required improvements

### A. Display lifecycle status prominently

On the planting details page:

- Display the planting's current lifecycle status prominently.
- Use clear, consistent status labels and styling.
- Make the status easy to distinguish from other planting information.
- Ensure the display works in both light and dark themes.
- Preserve the existing responsive layout and design conventions.

Where appropriate, briefly explain what the current status means.

### B. Provide a direct completion action

Introduce a clearly visible action on the planting details page that allows authorized users to mark a planting as fully harvested.

Requirements:

- Use an intuitive label such as **Mark harvesting as complete**.
- Display the action only when the planting is eligible for completion.
- Respect the existing permissions system.
- Provide appropriate success and error feedback.
- Prevent accidental or contradictory state changes.
- Avoid sending users through the general-purpose edit form just to complete harvesting.

Do not assume that the existence of a harvest record means the planting is eligible for completion.

### C. Improve the planting list

Investigate the existing planting list and determine whether a direct completion action can be incorporated without cluttering the interface.

If practical:

- Display lifecycle status clearly in the list.
- Provide a convenient completion action for eligible plantings.
- Respect permissions and existing responsive table behaviour.
- Avoid introducing excessive buttons or visual clutter.

If this would compromise usability or require disproportionate changes, keep the direct action on the details page and explain why.

### D. Confirmation

Before completing a planting, require confirmation through an appropriate confirmation interface.

The confirmation should:

- Clearly identify the action.
- Explain that the planting will be marked as fully harvested.
- Provide Cancel and Confirm actions.
- Prevent accidental submission.

Use existing project conventions for dialogs or confirmation interfaces. Do not introduce a new JavaScript framework or unnecessary dependencies.

### E. Preserve the existing edit checkbox

Retain the existing `harvest_complete` checkbox in the planting edit form.

It remains a valid way to update the planting while editing other information.

However, the dedicated completion action should be the more discoverable and convenient option.

## 4. Business logic and implementation constraints

- Preserve the existing lifecycle states and their meanings.
- Preserve the existing `harvest_complete` database field.
- Do not introduce another completion field or duplicate lifecycle logic.
- Both the dedicated action and edit-form checkbox must use consistent validation and business logic.
- Preserve existing permission restrictions.
- Do not compare planting input quantities with harvested output quantities.
- Do not introduce harvest quantity caps or cumulative quantity calculations.
- Do not automatically mark a planting as fully harvested when a harvest record is created.
- Preserve existing maturity-date and harvest-window calculations.

Investigate whether the existing implementation already has a suitable shared method or service for updating completion state. Reuse it where appropriate; introduce additional abstraction only if genuinely necessary.

## 5. Testing

Add or update tests covering:

- Lifecycle status is correctly displayed on the planting details page.
- Authorized users can access the completion action.
- Unauthorized users cannot complete a planting.
- Completion requires confirmation where applicable.
- Completing a planting updates its displayed lifecycle status.
- Ineligible plantings do not expose an inappropriate completion action.
- The existing edit-form checkbox continues to work.
- Both completion mechanisms produce consistent results.
- Existing lifecycle and harvest-related tests remain successful.

Test the actual user-facing interface where the project's testing setup permits, not just the underlying model or form.

## 6. Documentation

Update relevant documentation:

- Planting lifecycle documentation, if the interface or workflow description has changed.
- `docs/planning/observations.md`, if the original UX issue is tracked there.
- `docs/planning/roadmap.md`, if relevant.

Use existing repository paths if the proposed documentation restructuring has not yet been adopted.

## 7. Scope restrictions

Do not:

- Redesign the entire planting details page.
- Rework the planting lifecycle model.
- Introduce new lifecycle states.
- Remove the existing edit checkbox.
- Redesign harvest creation or editing.
- Introduce unrelated dashboard features or analytics.
- Refactor unrelated applications.
- Introduce unnecessary migrations, dependencies, or abstractions.

Keep the implementation focused on discoverability, convenience, consistency, and usability.

## 8. Final implementation report

Provide:

1. Investigation findings.
2. UX problems identified.
3. Changes implemented and the reasoning behind them.
4. Files changed.
5. Tests performed and actual results.
6. Permission behaviour.
7. Any database changes or migrations.
8. Documentation updated.
9. Remaining concerns or limitations.

Do not proceed to another task after completion. Return the changes and report for review.