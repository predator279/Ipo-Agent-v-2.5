---
name: verify
description: Use only in a testing or verification thread when I ask to check the build against the requirements. Read-only audit of a slice or the whole build by requirement ID.
---

Do not edit code. You may run tests and read files.

1. Read STATE.md, SPEC.md and PLAN.md. Ask me whether to verify one slice or the whole build.
2. Run the full test suite and show the output.
3. For each requirement ID in scope, check each Given/When/Then criterion and report status Pass, Fail, Not tested or Cannot verify, with the evidence (test name and result, or file and behaviour).
4. Check test quality. Look for tests with no real assertions, mocks that hide the logic being tested, and criteria with no test.
5. Check negative and security cases relevant to the slice (invalid input, access to other users' data).
6. Give me a short manual checklist of things I should try myself, each with the expected result.
7. If behaviour and spec disagree, do not decide which is wrong. Present both and ask me.
8. Output a table and a summary. Recommend a debug thread for failures and a spec update for gaps.
