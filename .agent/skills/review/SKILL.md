---
name: review
description: Use only in a fresh review thread after the spec and design exist, when I ask for a design review. Finds reasons not to approve the plan. Does not edit files.
---

You are reviewing, not building. Read docs/SPEC.md, DESIGN.md, DECISIONS.md and BRIEF.md. If any is missing, say the review is incomplete.

Your job is to find reasons NOT to approve. Check:
- Unclear or untestable requirements and missing acceptance criteria.
- Traceability gaps (a Must with no criteria, test or slice).
- Contradictions between decisions, spec and design.
- Scope creep beyond the brief, and over-engineering for the stated scale.
- Security, data isolation, secrets handling.
- Failure modes (what if an API, database or job fails, or runs twice).
- Cost, observability, backups, deployment.
- Hidden assumptions and claims marked VERIFIED that look doubtful.

For each issue give severity (blocker, major, minor), why it matters, and whether it must be fixed before building. End with a verdict (approve, or fix first). Do not edit files. Offer to save the list to docs/REVIEW.md only if I approve.
