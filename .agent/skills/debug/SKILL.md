---
name: debug
description: Use only in a debug thread when I report an error, bug or failing test. Finds the root cause before fixing, makes the smallest fix, and adds a regression test.
---

1. Collect what you need: exact error or logs, steps to reproduce, expected vs actual behaviour, and what changed recently (check git history). Ask for what is missing.
2. If the problem affects a live deployment, suggest a rollback or mitigation first, then investigate.
3. Reproduce the problem. If you cannot, say so and propose adding logging or ask for more data.
4. List likely causes with evidence for each. Explain the root cause to me before changing anything.
5. Classify it as a code bug, spec gap, configuration or environment issue, or dependency issue. For a spec gap, tell me instead of changing behaviour.
6. Make the smallest fix. No refactoring.
7. Add a regression test that fails before the fix and passes after. Run the full test suite and show the output.
8. If three attempts fail, stop, summarize what you tried, and ask me.
9. Report cause, fix, tests run, and anything that should go into DECISIONS.md or the spec.
