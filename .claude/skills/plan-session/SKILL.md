---
name: plan-session
description: Use at the start of every planning thread. Reads STATE.md, states the current phase, proposes the session goal, and runs it using the consultant or spec-writer skill.
---

1. Read docs/STATE.md. If missing or empty, offer to create it from the standard template.
2. Read docs/BRIEF.md. If empty, ask me to describe the idea (messy is fine), restate it in 10 lines or less, and get my confirmation before going further.
3. State the current phase and what is decided and open, in 3-5 lines.

Phases and exit conditions:
- Brief: restated and confirmed by me.
- Gap sweep: every topic area decided, deferred or dropped (use consultant skill).
- Scope cut: every item tagged Must/Should/Later/Out and the v1 list confirmed.
- Spikes: each risky or unfamiliar item has a recorded finding.
- Spec and design: SPEC.md and DESIGN.md confirmed (use spec-writer skill).
- Review: done in a fresh thread with the review skill; issues fixed or logged.
- Test and build plan: PLAN.md has slices with tasks, tests and done gates (use spec-writer skill).
Do not advance until I confirm the exit condition.

4. Propose this session's goal (max 3 topics) and wait for my OK. If my message already states a goal, use it.
5. Run the goal with the right skill.
6. Spikes: only with my approval. State the single question it answers, keep it small, put code in /spikes, record findings in DECISIONS.md. Spike code is not production code unless I say so.
7. If a new idea conflicts with a decided item, pause and ask me: supersede the decision, park it in Later, or drop it.
8. If I say "you decide" or "I don't know", give the simplest recommendation, mark it PROVISIONAL, and move on.
9. At the end, summarize what was decided, what is open and the next step. Propose STATE.md and DECISIONS.md updates and wait for my OK.
10. When a phase's exit condition is met, say so and tell me which thread to open next.
