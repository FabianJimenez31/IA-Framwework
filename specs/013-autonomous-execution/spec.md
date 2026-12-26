# Feature Specification: Autonomous Execution & Behavioral Evaluation

**Feature Branch**: `feature/013-autonomous-execution`
**Created**: 2026-12-26
**Status**: Reference implementation in PR #9. Production rollout pending.

## Context and objective

Complete IA-Framework with three capabilities: autonomous multi-agent orchestration, behavioral evaluations and persistent task execution. Preserve the existing build-time gates and the runtime governance defined in `002-agent-runtime`. The framework governs execution; it does not replace Codex, Claude Code, Hermes or the existing execution harness.

## Scope

- Engineering tasks that generate isolated, reviewable changes; no autonomous production deployment.
- A provider-neutral execution contract, reusable for governed digital employees through 002.
- A small reference implementation only where the existing harness cannot satisfy the contract.
- No new mandatory provider, cloud account, memory daemon or distributed infrastructure.

## User scenarios and acceptance

### US1 — Orchestrate independent agents (P1)
Given an approved specification and bounded task graph, when an orchestrator starts a run, it schedules ready independent tasks concurrently, honors dependencies and declared resource/path ownership, and assigns each task an isolated checkout and budget. Conflicting tasks serialize; cycles and missing dependencies are rejected. An executor cannot approve its own work. A fresh reviewer receives the evidence and diff but not the worker's reasoning. A failed gate parks or retries within the configured cap. No uncontrolled recursive spawning.

### US2 — Evaluate behavior (P1)
Given a versioned suite with fixtures, required cases and thresholds, when a candidate is evaluated, the runner uses the trusted base suite and records case-level evidence, model/runtime configuration and candidate revision. Deterministic assertions take priority; semantic judgments are versioned and calibrated, never the sole authority for critical checks. Missing suites, timeout, incomplete evidence or any critical failure block promotion. Compare candidates against a baseline on agreed repeated trials; report uncertainty. Workers cannot modify the protected evaluation or approval policy for their own run.

### US3 — Persist and resume (P1)
Given a run with a durable state record, when a worker/orchestrator crashes or the host restarts, the run resumes from the last committed checkpoint without redoing completed tasks. Expired work leases can be reclaimed safely; stale worker results cannot overwrite newer attempts. Non-idempotent external effects require reconciliation or human review before retry. Cancellation and budget expiration stop dispatch and revoke worker access. A schedule may trigger an approved queue; local interactive sessions are not a dependency.

### US4 — Govern results (P1)
Given proposed changes, the applicable existing Spec-Kit, CI lane, security and project checks run against the exact revision. The framework emits evidence linked to the task, run, revision and policy version. Protected policy/evaluation changes require independent human review. The default output is a branch/PR for human approval, not a merge or production change.

## Functional requirements

- FR-001: Version task/run manifests with goal, authorization, acceptance command or evaluation suite, dependencies, ownership, runtime, resource limits, retry cap and deadline.
- FR-002: Validate DAG, immutable inputs and explicit boundaries before dispatch.
- FR-003: Enforce bounded parallelism, path/resource leases, isolated environments and separate reviewer identity/context.
- FR-004: Persist task transitions, attempt IDs, leases, checkpoints, artifacts, budgets and approval decisions; support status, pause, resume, cancel and audit.
- FR-005: Reconcile external effects using idempotency keys where supported; otherwise park uncertain operations.
- FR-006: Version suites and fixtures; validate nonempty required cases, critical invariants, outcome correctness, tool use, permission compliance, task completion, retries, latency and cost (where observable).
- FR-007: Run evaluation from a trusted revision, pin evaluator configuration, capture evidence and distinguish pass, fail and inconclusive. Inconclusive is not approval.
- FR-008: Reuse existing quality-gate and lane mechanisms; do not silently bypass removed or unavailable checks. Reconcile documented versus active required checks before autonomous execution.
- FR-009: Treat untrusted workspaces as separate security domains. No production credentials, unrestricted network, cross-tenant state, privileged execution or automatic permission escalation by default.
- FR-010: Support adapters for existing runtimes/harness; verify real integration rather than inferring capabilities from docs. Support a deterministic fake adapter for tests.
- FR-011: Emit machine-readable evidence without secrets, raw reasoning, unnecessary personal data or production fixtures.
- FR-012: Preserve optional Engram policy; durable run state must not depend on a memory service.

## Initial success criteria (proposed for review)

- A five-task DAG with at least two independent workers completes in an isolated test repo; conflicting writes never overlap.
- Kill/restart the coordinator and a worker: completed tasks stay completed; no duplicate externally visible action; stale attempts rejected.
- Required behavior cases pass; inject a critical violation, missing evidence, suite tampering and budget exhaustion: each blocks promotion.
- Existing quality-gate regression suite passes; independent review and exact-revision evidence are present.
- At least one supported real runtime completes the pilot; fake-adapter results alone do not establish production readiness.

## Non-goals

General-purpose agent engine, self-authorizing agents, unattended production releases, guaranteed exactly-once external effects, replacement of existing harness, automatic activation in consumer projects.
