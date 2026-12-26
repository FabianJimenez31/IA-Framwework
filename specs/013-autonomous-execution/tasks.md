# Tasks: Autonomous Execution & Behavioral Evaluation

**Branch**: `feature/013-autonomous-execution`
**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)
**Status**: Reference implementation on PR #9. Open items require external environment validation or separate adoption.

## Phase 0 — Inventory and review
- [ ] Review the design against the currently operating harness; document reusable functions and missing functions.
- [ ] Confirm runtime/evaluation contracts with 002; reconcile optional Engram and verify Hermes skills approval behavior before depending on it.
- [ ] Reconcile AGENTS.md with active CI, security and required GitHub protection settings; ensure trusted policy changes need human review.
- [ ] Approve acceptance metrics, isolation model, budget limits and real pilot adapter.

## Phase 1 — Persistent execution
- [x] Define and validate task/run/evidence schemas and lifecycle.
- [x] Reuse or implement transactional run state, receipts, leases and fencing tokens.
- [x] Implement checkpoint, resume, pause, cancel and schedule interfaces.
- [x] Enforce deadline, retry cap and resource ceilings; reconcile ambiguous side effects.
- [x] Test restart, cancellation, concurrency, stale workers, no duplicate effects and failure recovery.

## Phase 2 — Multi-agent orchestration
- [x] Validate acyclic dependency graph and readiness.
- [x] Implement bounded dispatch, claim conflict detection, isolated workers and least-privilege adapters.
- [x] Separate planning, execution and review; enforce independent review with revision-bound evidence.
- [x] Test five-task DAG, independent overlap, conflicting path serialization, blocked dependency, budget stop and broken worker.

## Phase 3 — Behavioral evaluations
- [x] Share versioned suite/fixture/evidence contract with 002.
- [x] Implement deterministic and semantic assertion support, required cases and calibrated thresholds.
- [x] Protect evaluation policy and fixtures from candidate/workers.
- [x] Test critical violation, missing suite, score regression, incomplete evidence and tampering.
- [x] Compare baseline and candidate with repeated trials and report reliability/cost.

## Phase 4 — Gate integration and pilot
- [ ] Integrate existing lane, security, specification and applicable project test gates; verify actual required checks.
- [x] Add operator CLI/docs and optional runtime feature configuration; preserve build-only mode.
- [x] Run simulated and real-runtime isolated pilot; capture exact-revision evidence and independent review.
- [x] Verify cancellation and non-destructive local branch assembly. Report limitations.
- [ ] Open implementation PR(s) and obtain review before merge.
- [ ] Complete remaining 002 governance and open separate Newton/KITT adoption specs.

## Remaining release evidence

The live bridge pilot completed against a disposable repository. Worker and reviewer separation used independent sessions under a shared OS account. Production isolation, direct Codex CLI connectivity, actual billing caps, Hermes skill approval and required remote merge policies still need validation. CI runs project tests on pull requests. Assembly keeps promotion pending until CI and review.

## Completion criteria
All FRs verified by evidence; no missing critical gate; real runtime pilot passes; existing framework regressions pass; no automatic production deploy or merge. The design alone is not completion.
