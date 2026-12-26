# Tasks: Autonomous Execution & Behavioral Evaluation

**Branch**: `feature/013-autonomous-execution`
**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)
**Status**: Design draft. All implementation tasks pending.

## Phase 0 — Inventory and review
- [ ] Review the design against the currently operating harness; document reusable functions and missing functions.
- [ ] Confirm runtime/evaluation contracts with 002; reconcile optional Engram and verify Hermes skills approval behavior before depending on it.
- [ ] Reconcile AGENTS.md with active CI, security and required GitHub protection settings; ensure trusted policy changes need human review.
- [ ] Approve acceptance metrics, isolation model, budget limits and real pilot adapter.

## Phase 1 — Persistent execution
- [ ] Define and validate task/run/evidence schemas and lifecycle.
- [ ] Reuse or implement transactional run state, receipts, leases and fencing tokens.
- [ ] Implement checkpoint, resume, pause, cancel and schedule interfaces.
- [ ] Enforce deadline, retry cap and resource ceilings; reconcile ambiguous side effects.
- [ ] Test restart, cancellation, concurrency, stale workers, no duplicate effects and failure recovery.

## Phase 2 — Multi-agent orchestration
- [ ] Validate acyclic dependency graph and readiness.
- [ ] Implement bounded dispatch, claim conflict detection, isolated workers and least-privilege adapters.
- [ ] Separate planning, execution and review; enforce independent review with revision-bound evidence.
- [ ] Test five-task DAG, independent overlap, conflicting path serialization, blocked dependency, budget stop and broken worker.

## Phase 3 — Behavioral evaluations
- [ ] Share versioned suite/fixture/evidence contract with 002.
- [ ] Implement deterministic and semantic assertion support, required cases and calibrated thresholds.
- [ ] Protect evaluation policy and fixtures from candidate/workers.
- [ ] Test critical violation, missing suite, score regression, incomplete evidence and tampering.
- [ ] Compare baseline and candidate with repeated trials and report reliability/cost.

## Phase 4 — Gate integration and pilot
- [ ] Integrate existing lane, security, specification and applicable project test gates; verify actual required checks.
- [ ] Add operator CLI/docs and optional runtime feature configuration; preserve build-only mode.
- [ ] Run simulated and real-runtime isolated pilot; capture exact-revision evidence and independent review.
- [ ] Verify cancellation and rollback; report measured performance and limitations.
- [ ] Open implementation PR(s) and obtain review before merge.
- [ ] Complete remaining 002 governance and open separate Newton/KITT adoption specs.

## Completion criteria
All FRs verified by evidence; no missing critical gate; real runtime pilot passes; existing framework regressions pass; no automatic production deploy or merge. The design alone is not completion.
