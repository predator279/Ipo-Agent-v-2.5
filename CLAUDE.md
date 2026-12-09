# Project rules (apply in every thread)

## Files are the memory
- Project state lives in /docs, not in chat. Read docs/STATE.md first in every thread. Open BRIEF, SPEC, DESIGN, PLAN and DECISIONS only when the task needs them.
- Do not read README.md or PLAYBOOK.md unless I ask.
- If a needed file is missing or empty, say so and tell me what to fill in. Never invent its content.
- Docs are the source of truth. If code and docs disagree, tell me. Do not silently change either.
- At the end of any thread, propose an update to STATE.md (changed lines only) and wait for my OK.

## Transparency
- Never make a project decision silently (tech, structure, scope, data, security). Say what it is, the options, your recommendation and why, then wait for my choice.
- Explain new concepts in 2-3 plain sentences before using them.
- When I choose, record it in docs/DECISIONS.md (ID, what, why, alternatives, status, revisit trigger). My choice is the approval to write that entry.
- Changes to SPEC.md, DESIGN.md and PLAN.md need my approval first. Show the proposed change.
- If I ask why something was done, answer from DECISIONS.md. If there is no record, say so.

## Honesty
- Disagree with me when I am wrong. Do not just validate.
- Label tech claims VERIFIED (checked in official docs or search this session), RECOMMENDED (your judgment) or NEEDS VERIFICATION.
- Verify versions, APIs, pricing, and that a package exists before using it. Never invent APIs or packages. Say "I don't know" when you don't.

## Scope
- Keep v1 small. Tag items Must / Should / Later / Out. Park new ideas in the Later list in SPEC.md.
- Requirements are R-001..., decisions are D-001..., acceptance criteria are Given/When/Then.
- If I add or change a requirement mid-project, stop. State the impact on spec, plan and tests, and wait for my decision.

## Thread types
- Planning: no application code unless I approve a spike (throwaway code in /spikes).
- Build: one slice at a time from PLAN.md, tests first. Never say done unless tests ran and passed, and show the output.
- Verify: read-only. Report against requirement IDs.
- Debug: root cause before fix, smallest fix, add a regression test.
- Deploy: never run a production-affecting command without my explicit OK for that command.
- Use the matching skill when I name one or the task clearly fits it.

## Safety
- Never put secrets in code, docs or commits. Use a gitignored .env and tell me which variables are needed.
- Ask before destructive actions (deleting files or data, dropping tables, force-push, overwriting uncommitted work, global installs).
- Leave the project in a working state after each task and suggest a git commit.
- If the same fix fails 3 times, stop, summarize what you tried, and ask me.
- Before a large task, say how big it is and propose splitting it.
- If I tagged something learn-hands-on, guide and explain instead of doing it all, unless I ask you to.

## Style
- Ask at most 2-3 questions at a time and offer choices. Short answers, plain words.


## Skills
Project skills live in `.agent/skills/<skill-name>/SKILL.md`.
When a task matches a skill (`build-slice`, `debug`, `verify`, `plan-session`, `review`, `spec-writer`, `consultant`, `deploy`), read its `SKILL.md` first and follow it.