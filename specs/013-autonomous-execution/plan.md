# Implementation Plan: Autonomous Execution & Behavioral Evaluation

**Branch**: `feature/013-autonomous-execution`
**Status**: Reference implementation under review. See [operator guide](../../docs/autonomy.md).

## Implementation notes

The approved manifest supplies the plan. The reference coordinator uses SQLite WAL, POSIX locks and dependency-ordered file snapshots. A temporary Git object store quarantines candidate changes through the security preflight. The coordinator accepts only bounded text files, then publishes a local review branch on explicit assembly. Execution adapters include a fixture, a file bridge for separately managed agents, and an experimental Codex CLI adapter. The standalone evaluator supports trusted 002 executable suites. No external runtime, automatic release or business integration is required to use the existing build harness.

Two synthetic pilots each used two live workers and one independent reviewer via the file bridge. Five tasks completed in one attempt each, with eight deterministic checks and five subsequent functional assertions per pilot. The pilot environment shared one OS account. This verifies delegation and handoff, not isolation between mutually untrusted tenants. Direct Codex CLI startup was blocked by a read-only runtime home. External verifier authentication, hard provider limits and deployment approval remain operator responsibilities.
**Spec**: [spec.md](spec.md)

## Architecture

1. Existing IA-Framework remains the policy and build-time layer (specs, hooks, lanes, scanners, quality evidence).
2. Execution control plane translates approved manifests into bounded dispatch/leases, durable checkpoints and independent review. Prefer adapting the existing harness rather than creating a parallel scheduler.
3. Runtime adapters expose submit, poll, checkpoint/resume where supported, cancel and evidence retrieval. Capability negotiation fails closed; no assumption that all adapters support native resume.
4. Evaluation layer executes trusted, versioned suites against exact candidate/configuration. Existing tests remain mandatory. Extend the 002 executable-eval contract rather than creating a conflicting standard.
5. Consumer integration handles repository/workspace, tenant boundary, credentials and approvals. Newton/KITT are separate adoption PRs.

## Proposed technical defaults (subject to compatibility review)

- Python 3 standard library for contract/reference runner; shell/Makefile for existing CLI integration.
- SQLite WAL for a local single-host proof of concept, only if no existing durable store is reusable. Use tested transactions and lease fencing. No Redis/PostgreSQL requirement in the initial phase.
- Git worktree per ticket for path separation, plus container/VM or equivalent restricted execution for actual isolation (worktrees alone are not a security boundary).
- Runtime execution behind adapters. No model/provider hardcoding; baseline fake adapter then one real adapter compatible with the existing harness.
- Reuse existing CI lane classifier and security preflight; restore or replace missing final enforcement before unattended promotion. Keep trusted gate config outside worker write authority.
- Keep run state outside Git; version only definitions, fixtures and redacted test evidence.
- No live production data or secrets in fixtures, logs, or this public repository.

## Contracts

Task manifest: task_id, goal, source_revision, dependencies, path/resource claims, executor profile, acceptance checks, eval suite revision, permissions, timeout, max_attempts, cost ceiling and idempotency scope.

State machine: QUEUED -> READY -> LEASED -> RUNNING -> VERIFYING -> REVIEW_REQUIRED -> SUCCEEDED. BLOCKED, FAILED and CANCELLED are explicit terminal states; retries create a new attempt after safe reconciliation. PAUSED stops new dispatch and preserves state.

Evidence: run_id, task_id, attempt_id, candidate_sha, policy_sha, suite_version, provider/config, timestamps, resource usage (unknown is explicit), case results, gate outcomes, review status and artifact references. Do not mark a successful state solely from a model assertion.

## Implementation sequence

A. Inventory existing live harness and 002 runtime design; map capability gaps and confirm provider-neutral adapter/eval contract. Inspect the open observability-evidence PR without depending on unmerged work. Fix docs/gate configuration drift separately.
B. Implement the shared contracts and durable run lifecycle (or bridge to equivalent existing components). Test recovery, cancellation, concurrency, expired leases and budget accounting.
C. Add deterministic DAG dispatcher, claim conflict detection, separate worker/reviewer roles, isolated execution and artifact handoffs. Parallelism is bounded.
D. Implement behavioral evaluator contract and trusted suite runner; test baseline comparison, thresholds, critical failures, tampering and inconclusive outcomes. Make 002 use the same evaluation format; refresh its stale mandatory-memory dependency to current optional policy.
E. Wire existing checks and exact-revision evidence; provide proposed commands `make task-plan`, `task-run`, `task-status`, `task-pause`, `task-resume`, `task-cancel`, `agent-eval`. Actual command names are contingent on inventory.
F. Pilot in an isolated test repository with one real runtime, using five bounded tasks. No autonomous merge, deploy or business-system side effects. Report costs, success, recovery and review outcomes.
G. Complete 002 skills governance against a verified Hermes instance, then adopt in Newton/KITT by separate specifications.

## Verification and rollback

Test-first implementation, deterministic fixtures and a real adapter smoke test; run applicable existing gates on the candidate. Verify worker isolation and no access to protected policies. Compare baseline against candidate in repeat trials. Test crash/restart, stale leases, cancellation, time/budget caps and uncertain side effects. Leave automation disabled by default. Rollback disables dispatch, drains/cancels active work safely, preserves audit state and reverts code by PR; no destructive automatic database reset.

## Open decisions

- Existing harness inventory and actual orchestration/persistence capabilities are not yet verified.
- Choose real pilot adapter after inventory; Hermes governs business employees while Codex/Claude may execute engineering tickets.
- Confirm risk rules, cost budget and semantic evaluator calibration per consumer.
- Confirm branch protection and enforce required checks (including exact candidate revision); current public main does not establish consumer deployment configuration.
