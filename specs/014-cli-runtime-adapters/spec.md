# Feature: Claude Code and OpenCode runtime adapters

**Branch**: `feature/014-cli-runtime-adapters`
**Created**: 2026-12-26

**Superseded authentication behavior:** [015-native-cli-auth](../015-native-cli-auth/spec.md) preserves native client logins and replaces the original API-key-only profile setup.

## Purpose

Extend the autonomous execution capability introduced in 013 without a new scheduler, database, required provider or production deployment. Support Claude Code and OpenCode as selectable workers and independent reviewers and preserve the existing Codex, bridge and fixture modes.

## Requirements

- The approved manifest selects a default profile/model and may override them per task and reviewer. A task can be implemented by one provider and reviewed by another. No implicit provider fallback and no mixing fixture mode with real profiles.
- The new CLI runtimes receive only a bounded, approved text snapshot and a fresh task/review request. They return strict JSON claim contents or an explicit review decision. The coordinator alone materializes outputs; existing acceptance checks, quarantined Git objects, security preflight, behavioral verification, lease fencing and reservations apply unchanged.
- Each invocation uses a private transient home, restricted environment and no model-accessible shell, file, external skill or MCP tools. OpenCode V1 and V2 have distinct permission schemas; select the correct policy from the version, require a private standalone service for V2 and reject unknown versions.
- Explicit runtime/model selection is part of the manifest fingerprint and recorded in task evidence and review receipts. Usage is limited to non-sensitive token totals.
- Timeouts, cancellation, invalid or truncated responses, permission violations, absent credentials, unsupported CLI versions and unexpected outputs fail closed. Host isolation, provider-side budget enforcement and credential provisioning remain operator responsibilities.

## Acceptance

Unit and subprocess-contract tests cover both CLI protocols, independently configured runtimes, strict responses, cancellation, output boundaries, review receipts and compatibility with existing tasks. No production promotion or claim of live provider validation without a credentialed pilot. Documentation covers activation and compatibility.
