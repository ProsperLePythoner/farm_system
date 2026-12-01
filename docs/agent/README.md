# Farm System — Agent Development Guidelines

## 1. Purpose

This document establishes the development standards, implementation principles, and operational expectations for AI coding agents working on the Farm System project.

All agents must follow these guidelines alongside the instructions contained in their assigned implementation briefs.

The objective is to maintain a reliable, efficient, understandable, and maintainable Django application without introducing unnecessary complexity.

---

## 2. Core Development Philosophy

### 2.1 Simplicity and efficiency

Always prefer the simplest implementation that correctly satisfies the requirements.

- Make the smallest reasonably maintainable code changes.
- Reuse existing project functionality and established implementation patterns.
- Prefer Django's built-in functionality over unnecessary custom implementations.
- Avoid introducing abstractions without a demonstrated need.
- Avoid unnecessarily complex algorithms.
- Avoid premature optimization.
- Avoid introducing additional dependencies unless genuinely justified.
- Do not duplicate existing functionality.

Complexity must be justified by an actual requirement, not personal preference.

### 2.2 Preserve existing functionality

Treat the existing application as an interconnected system.

Before modifying anything:

1. Inspect the relevant implementation.
2. Understand its dependencies and interactions.
3. Identify existing business rules.
4. Determine which other application components might be affected.

Do not modify unrelated functionality merely because an opportunity for refactoring presents itself.

Preserve existing behaviour unless the assigned task explicitly requires changing it.

### 2.3 Understand before implementing

Never assume the cause of an observed problem.

Investigate the existing implementation before proposing changes.

Where multiple solutions are possible, evaluate them against:

- Simplicity.
- Correctness.
- Maintainability.
- Compatibility with existing architecture.
- Performance where relevant.

Choose the least complicated solution that adequately satisfies these requirements.

---

## 3. Repository Inspection

Before implementation, inspect the relevant files and understand their responsibilities.

Depending on the task, this may include:

- Django models.
- Forms and validation logic.
- Views and URL configurations.
- Templates.
- Static CSS and JavaScript.
- Authentication and authorization.
- Services and utility functions.
- Database migrations.
- Automated tests.
- Relevant documentation.

Follow existing naming conventions, application boundaries, and architectural patterns.

Do not create new files or architectural components without establishing that they are necessary.

If the implementation brief does not provide sufficient context, investigate the repository rather than guessing.

---

## 4. Business Logic and Data Integrity

Farm System manages real agricultural and commercial operations. Its business rules must therefore take precedence over superficial implementation convenience.

Agents must:

- Preserve established business rules.
- Avoid making unsupported assumptions about agricultural operations.
- Maintain consistency between related database records.
- Respect existing foreign-key relationships and deletion behaviour.
- Avoid accidental modification of historical business records.
- Consider decimal precision and financial calculations carefully.
- Distinguish between related but fundamentally different business concepts.

For example:

- Planting quantities and harvested quantities are not necessarily comparable.
- A planting being ready for harvest does not mean it has been fully harvested.
- An outstanding payment is not necessarily overdue.
- An order's selling price should not change merely because a product's standard price changes later.

When a business rule is unclear, investigate existing documentation and implementation. If it remains ambiguous, document the uncertainty and request clarification rather than inventing a rule.

---

## 5. Database and Migration Discipline

Database modifications must be deliberate.

- Do not introduce migrations unless necessary.
- Avoid unnecessary schema changes.
- Preserve existing records and relationships.
- Consider existing production data when modifying models.
- Inspect migration dependencies before introducing new migrations.
- Never casually delete, reset, or rewrite migrations.
- Do not perform destructive production database operations.
- Ensure migrations are compatible with the existing database environment.

When a migration is necessary, explain its purpose and potential implications.

Do not assume that a change which works with an empty development database is automatically safe for an existing production database.

---

## 6. Security and Permissions

Preserve the application's existing authentication and role-based authorization architecture.

Every modification involving protected functionality must respect existing permissions.

Agents must:

- Avoid bypassing authorization checks.
- Preserve existing role restrictions.
- Validate user-submitted data.
- Avoid exposing sensitive information.
- Use Django's established security mechanisms.
- Consider CSRF protection and other relevant web security requirements.
- Avoid weakening existing security controls for implementation convenience.

Do not introduce new permissions or alter existing role definitions unless explicitly required.

---

## 7. Testing and Verification

Every meaningful code change must receive appropriate testing.

### 7.1 Testing expectations

Depending on the task:

- Add regression tests for identified defects.
- Test expected behaviour.
- Test relevant invalid inputs and boundary conditions.
- Test authorization where permissions are involved.
- Test interactions with related application components.
- Preserve existing test coverage.

Prefer extending the existing testing infrastructure over introducing new frameworks or unnecessary testing abstractions.

### 7.2 Test execution

Run the most relevant tests first.

Where practical, run the broader application test suite afterward.

Never claim that tests pass without actually executing them.

If tests cannot be executed, clearly explain:

- Which tests were not executed.
- Why they could not be executed.
- What alternative verification was performed.

Distinguish between implementation completion and verified completion.

---

## 8. Scope Management

Implementation briefs define the scope of individual tasks.

Agents must respect those boundaries.

Do not:

- Introduce unrelated features.
- Perform large-scale refactoring without authorization.
- Redesign unrelated interfaces.
- Change unrelated business logic.
- Add speculative functionality.
- Modify dependencies unnecessarily.

If another problem is discovered during implementation:

1. Determine whether it directly affects the assigned task.
2. Address it only if necessary for correctness.
3. Otherwise, document it as a separate observation for future consideration.

A task should remain focused and independently reviewable.

---

## 9. Frontend and User Experience

When modifying templates, CSS, or JavaScript:

- Preserve the existing visual design system.
- Reuse established design tokens and components.
- Maintain consistency between light and dark themes.
- Consider responsive layouts.
- Preserve accessibility.
- Provide useful validation feedback.
- Avoid unnecessary JavaScript when Django and HTML can handle the requirement.
- Avoid introducing new frontend dependencies without justification.

Do not make visual changes outside the scope of the assigned task.

---

## 10. Documentation Maintenance

Documentation is part of the development process, not an optional afterthought.

After completing a significant implementation, review the relevant documentation.

### 10.1 Primary project documentation

| Document | Responsibility |
|---|---|
| `docs/planning/observations.md` | Problems, concerns, and proposed enhancements. |
| `docs/planning/roadmap.md` | Approved development priorities and implementation progress. |
| `docs/architecture/architecture_decisions.md` | Significant architectural decisions and their reasoning. |

### 10.2 Additional documentation

Update relevant technical documentation whenever implementation changes make its existing descriptions inaccurate.

Examples include:

- Database design.
- Codebase architecture.
- User permissions.
- Application workflows.
- Deployment and maintenance procedures.
- User guides.

### 10.3 Documentation rules

- Do not mark a feature implemented without verification.
- Do not introduce contradictory descriptions.
- Preserve useful historical information.
- Avoid duplicating information across documents.
- Keep documentation consistent with actual implementation.
- Record significant architectural decisions where appropriate.

Not every task requires updating every document.

---

## 11. Code Quality

All submitted changes should be:

- Readable.
- Consistent with existing conventions.
- Appropriately organized.
- Maintainable.
- Free of unnecessary duplication.
- Compatible with the existing application.

Use descriptive names and straightforward control flow.

Avoid clever but unnecessarily difficult implementations.

Comments should explain non-obvious reasoning rather than simply restating what the code does.

Do not leave temporary debugging code, unused imports, or unnecessary development artifacts.

---

## 12. Implementation Workflow

Follow this sequence for every assigned task.

### Step 1: Understand

Read the implementation brief and inspect relevant repository components.

### Step 2: Investigate

Identify the actual problem, its cause, and the affected components.

### Step 3: Plan

Determine the smallest appropriate implementation and identify potential risks.

For straightforward changes, avoid producing unnecessarily elaborate plans.

### Step 4: Implement

Make focused changes while preserving unrelated functionality.

### Step 5: Verify

Execute relevant tests and inspect the resulting changes.

### Step 6: Document

Update the relevant project documentation.

### Step 7: Report

Provide a concise implementation report.

Do not proceed to unrelated tasks without explicit authorization.

---

## 13. Final Implementation Report

Every completed task must conclude with a report containing:

1. **Objective:** What was being addressed?
2. **Root cause:** What caused the original problem, if applicable?
3. **Implementation:** What was changed and why?
4. **Files modified:** List the affected files.
5. **Database changes:** Were migrations introduced? Explain why.
6. **Testing:** Which tests were executed, and what were their results?
7. **Documentation:** Which documents were updated?
8. **Outstanding concerns:** Are there unresolved issues or limitations?

Be transparent about incomplete work.

Never claim successful implementation, testing, or deployment without evidence.

---

## 14. Final Principle

Farm System should remain a practical, reliable, and maintainable agribusiness management application.

The objective is not to maximize the amount of code, introduce sophisticated architectural patterns, or implement every conceivable feature.

It is to solve genuine business problems through clear, efficient, and dependable engineering.

**Build only what is necessary, implement it correctly, verify it thoroughly, and document decisions that matter.**