---
name: build-slice
description: Use only in a build thread when I ask to build a slice of the plan. Builds one slice from PLAN.md with tests first and stops when the tests pass.
---

1. Read STATE.md, then the chosen slice in docs/PLAN.md, its requirement IDs and criteria in SPEC.md, and the decisions it references. Ask me which slice if unclear.
2. Check the repo state. If there are uncommitted changes, tell me and suggest a commit first.
3. Restate the slice's tasks and criteria. For a non-trivial slice, give a short plan. Wait for my OK.
4. Write the tests first, then the code in small steps. Stay inside the slice.
5. Ask before adding any dependency. Check that the package exists and is maintained.
6. If you hit a spec gap or a conflict, stop and report it with options. Do not guess silently.
7. Run the tests and the lint command from STATE.md. Show the actual output. If tests cannot run, say so.
8. If the same problem fails 3 times, stop and ask me.
9. Final report: files changed, requirement IDs satisfied or not, test command and result, deviations from the plan, spec gaps, suggested commit message. Propose a PLAN.md status update. Never claim done without test evidence.
