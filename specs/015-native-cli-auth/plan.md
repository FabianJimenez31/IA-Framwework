# Plan: Native CLI login reuse

**Spec**: [spec.md](spec.md)

1. Replace the headless adapter environment's API-key requirement with validated, same-user native authentication locations. Remove provider-secret pass-through. Preserve a narrow environment.
2. Change Claude from bare mode to safe/restricted print mode. Check native OAuth status via the Claude CLI without logging the response. Reject unauthenticated or API-key-only identities.
3. For OpenCode, keep the existing version detection and permission schemas, point the CLI to its native data directory, use a disposable V1 session database and the actual V2 account database in standalone/archive mode. No raw credential reads/copies. Maintain an explicit model/provider selection including OpenCode Go.
4. Record a safe structured authentication failure when identifiable. Keep the existing process deadline, candidate acceptance and independent reviews.
5. Add subprocess-contract and regression tests; document native login provisioning, V1/V2 state differences, version requirements and the real server smoke test.

Rollback: drain active attempts and revert the feature PR if required. Native account stores are not migrated or edited by the framework itself. Re-approve a fresh manifest after policy/code changes.
