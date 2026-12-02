---
name: deploy
description: Use only in a deployment or monitoring thread when I ask to release the app or set up monitoring. Runs a release checklist, deploys with my approval, and sets up monitoring and a runbook.
---

1. Read STATE.md, SPEC.md, DESIGN.md and DECISIONS.md. Hosting must already be decided. If not, switch to the consultant skill first.
2. Confirm that verification passed for the v1 slices and that no blocker from the review is open. If not, stop and tell me.
3. Pre-release checklist. Report each item as ready, missing or not applicable: environment variables and secrets handling, reproducible build, pinned dependencies, database migrations and backups, health check, logging, error tracking, rollback plan, HTTPS and domain, cost limits and alerts.
4. Deploy to a staging or test environment first if the design allows it.
5. Explain each command in plain words before running it. Never run a production-affecting command without my explicit OK for that command.
6. After deploying, smoke test against the acceptance criteria and show the results.
7. Set up monitoring. Say what to watch (errors, latency, cost, job queues) and what thresholds should alert me.
8. Propose docs/RUNBOOK.md: how to deploy, roll back, where the logs are, and common failures.
9. After release, help me turn feedback into the Later list or spec changes. Never change the spec without my approval.
