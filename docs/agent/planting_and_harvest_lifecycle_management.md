# Agent Implementation Brief 002: Planting and Harvest Lifecycle Management

## 1. Objective

Investigate and improve how the Agribusiness Management System represents the lifecycle of a planting and its relationship with harvest records.

The system should clearly distinguish these planting states:

1. **Growing** — the planting has not yet reached its expected harvest window.
2. **Ready for harvest** — the planting has reached its expected harvest window.
3. **Partially harvested** — at least one harvest has been recorded, but harvesting is not yet complete.
4. **Fully harvested** — harvesting has explicitly been marked as complete.

The central requirement is that recording a harvest must not automatically imply that the entire planting has been harvested.

## 2. Mandatory instructions

Before proceeding, read and follow `docs/agent/README.md`.

Its development principles, implementation workflow, testing requirements, scope restrictions, and documentation standards apply throughout this task.

## 3. Investigation

Before modifying anything, inspect the existing implementation, including:

- Planting and harvest models.
- Planting creation and editing forms.
- Harvest creation and editing workflows.
- Views, templates, and relevant querysets.
- Existing maturity-date and harvest-window calculations.
- Existing status fields, properties, or helper functions.
- Tests covering planting and harvest behaviour.

Establish how the system currently determines planting readiness and whether it already tracks any aspect of harvest completion.

Identify the root architectural or business-logic limitations before proposing changes.

## 4. Business rules and constraints

The following rules must be preserved:

- One planting may produce multiple harvest records.
- Planting input quantities and harvested output quantities may use different units. Do not compare them as though they were equivalent.
- Do not introduce a maximum harvest quantity based on planting quantity.
- Do not infer that a planting is fully harvested merely because a harvest record exists.
- Do not introduce cumulative harvest limits without an explicitly established business rule.
- Preserve existing maturity-date and harvest-window behaviour unless investigation identifies a genuine defect.

A fully harvested state must have a reliable basis. If the existing data cannot establish completion, investigate the simplest maintainable way to let an authorized user explicitly mark a planting as fully harvested.

## 5. Implementation requirements

Implement the lifecycle improvements using the smallest maintainable changes that fit the existing architecture.

The implementation should:

- Represent the four lifecycle states clearly.
- Keep planting status distinct from the status of individual harvest records.
- Ensure status transitions behave consistently when harvest records are created, edited, or deleted.
- Prevent contradictory or misleading status combinations.
- Make the planting's current lifecycle state understandable in the relevant interface.
- Preserve existing permissions and validation behaviour.

Do not introduce a complicated workflow engine, unnecessary abstractions, or unrelated UI redesigns.

If the investigation reveals that the proposed states cannot be implemented safely without clarifying an existing business rule, document that issue rather than inventing a rule.

## 6. Tests

Add or update automated tests covering, at minimum:

- A planting that has not reached its expected harvest window.
- A planting that has reached its expected harvest window.
- A planting with one or more harvest records that is not yet fully harvested.
- A planting explicitly marked as fully harvested.
- The effect of editing or deleting harvest records on planting status.
- Relevant permission restrictions.
- Existing maturity-date and harvest-window behaviour.

Also verify that the implementation does not compare planting input quantities with harvested output quantities.

## 7. Documentation

Update relevant documentation after implementation:

- `docs/planning/observations.md` — mark the original lifecycle issue as resolved, if the proposed structure has been adopted.
- `docs/planning/roadmap.md` — update the implementation status where relevant.
- Relevant architecture or business-rule documentation — explain the lifecycle states and how completion is determined.

Do not create an Architecture Decision Record unless the implementation introduces a meaningful architectural decision.

If the documentation folder restructuring has not yet happened, use the existing repository paths instead of creating duplicate documentation files.

## 8. Scope restrictions

Do not:

- Redesign the entire planting or harvest system.
- Introduce harvest quantity caps.
- Change the meaning or units of existing quantity fields.
- Implement crop analytics or reporting.
- Introduce unrelated notifications.
- Refactor unrelated applications.
- Perform unnecessary database migrations.

## 9. Final report

When implementation is complete, provide:

1. **Investigation findings:** How the existing lifecycle worked and what was missing.
2. **Root cause:** Why the system could not reliably communicate harvest completion.
3. **Implementation:** What changed and why.
4. **Lifecycle rules:** How each state is determined and how a planting becomes fully harvested.
5. **Files changed:** A concise list with explanations.
6. **Tests:** What was run and the actual results.
7. **Database changes:** Whether migrations were necessary.
8. **Documentation:** What was updated.
9. **Remaining concerns:** Any unresolved business rules or limitations.

Do not begin another task after completing this one. Return the report and changes for review.