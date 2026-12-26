# Plan: Additional CLI runtimes

**Spec**: [spec.md](spec.md)

1. Preserve the 013 coordinator and process-group timeout/cancellation handling; extract a common bounded process transport.
2. Implement Claude Code's tool-free stream JSON protocol with bare mode and isolated configuration. Implement OpenCode's JSON event protocol with version-specific deny-by-default settings. For V2, require standalone and deny all tools, plugins, skills, MCP and web search.
3. Pin the selected model in the reviewed manifest. Resolve the worker and reviewer independently; allow explicit task-level overrides. Keep all fixture-based runs separate from real runtimes.
4. Reuse the trusted bridge claim-output validation and apply the same acceptance, security, evaluation and Git candidate pipeline; record profile/model and token usage per role.
5. Test with disposable subprocess executables that assert commands, config, isolation, input and response contracts. Test cross-runtime DAG completion and fail-closed conditions. Verify Spec-Kit and touched harness lanes.
6. Document version requirements and provider secret mapping. Keep CLI installation, real credentials, operating-system isolation, actual spend verification and final promotion outside the scope of this PR.

Rollback: disable the new profiles and revert the PR after draining active attempts. Use newly approved manifests after policy changes. No schema migration or changes to production are required.
