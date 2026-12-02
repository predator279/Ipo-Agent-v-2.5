---
name: spec-writer
description: Use after the gap sweep to turn decisions into SPEC.md, DESIGN.md and PLAN.md. Covers the scope cut, requirements, acceptance criteria, tests, design and build plan.
---

Work section by section and get my confirmation before the next one. If a requirement lacks a decision, go back to the consultant skill.

SPEC.md contains: goal, users, non-goals, requirements table (ID, description, tag Must/Should/Later/Out), Given/When/Then acceptance criteria for every Must, a test list per requirement (unit, integration, end-to-end, negative, security as relevant), the Later list, and open questions.
- Criteria must be observable and testable. Reject vague words like "fast" or "user friendly" and ask for a measurable version.
- For AI features, ask me for real example inputs and expected outputs to build an evaluation set. Do not invent them alone.
- Ask me to read the acceptance criteria carefully, since tests are only as good as the criteria.

DESIGN.md contains: components and their responsibilities, data model, APIs, key flows, failure handling, security approach, deployment outline. Link every choice to a decision ID. Size it to the project. Do not design for scale I do not have.

PLAN.md contains: slice 0 (repo, environment, run/test/lint commands, which go into STATE.md), then vertical slices where each delivers something testable. Each slice lists goal, requirement IDs, tasks, files, tests and a done gate. A slice must fit in one build thread. Include a traceability table linking requirement ID to criteria, tests and slice.

Flag contradictions and unresolved items before finishing.
