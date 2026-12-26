# Feature: Native CLI authentication

**Branch**: `feature/015-native-cli-auth`

## Problem

The real server pilot stopped before any model call because the CLI adapters required exported provider API keys. The installed Claude Code client is already authenticated with a Claude subscription, and OpenCode V1 already has accounts managed by its own client. The framework must use those native logins, not implement or require separate API authentication.

## Requirements

- Invoke the official Claude Code, Codex and OpenCode CLI binaries; native client accounts are the authentication authority. Do not require, export, read, copy or pass provider API keys, OAuth tokens or credential contents.
- Claude Code uses its existing OAuth login, with an authentication-status check and a new restricted, tool-free session. No bare mode, API credential fallback, interactive login, account substitution or existing conversation continuation.
- OpenCode V1 uses the native data directory for its saved accounts and a temporary per-call session database. V2 stores accounts in its native SQLite database and must use that store with a private standalone, archived execution. Keep generated configuration and working directories separate and deny external tools, plugins and MCP as before.
- Respect native client configuration paths configured by the same trusted OS operator. Do not use another user's account or group/world-writable authentication directories. The client may manage its own account refreshes and logs; the framework never manipulates credential files or native account databases.
- Keep the existing DAG, independent role review, bounded subprocess handling, screening, evidence and lease fencing. Authentication failures must fail closed. Use a dedicated trusted account, filesystem boundary, provider quotas and provider-only egress for real operation. Native authentication is not a license to bypass subscription limits.

## Acceptance

Contract tests simulate the native CLI command surface without API keys; assert re-use of native account location, no secret passthrough, permission constraints, V1/V2 storage separation, invalid/missing native login and cross-runtime co-ordination compatibility. The operator must repeat the actual pilot on the authenticated server; no claim of that result is made by local fixture tests.
