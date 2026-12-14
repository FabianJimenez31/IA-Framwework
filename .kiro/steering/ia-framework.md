---
inclusion: always
---

# IA-Framework: Project Constitution for Kiro

This workspace is governed by IA-Framework. The rules below are not suggestions;
local git hooks and CI enforce them, and work that ignores them will be blocked
at commit or push time.

## Use this project's spec layout, not Kiro's

**Do not create a Kiro spec tree.** This project already has one, and Kiro's
default artifacts collide with it — `tasks.md` is the same filename in both.

| Kiro default | Use instead |
|---|---|
| `requirements.md` | `specs/<slug>/spec.md` |
| `design.md` | `specs/<slug>/plan.md` |
| `tasks.md` | `specs/<slug>/tasks.md` |

Create a task with `make spec-new`, which generates the branch and the three
artifacts together. `<slug>` must match `NNN-kebab-case` (e.g. `001-user-login`)
and the branch must be `feature/<slug>`. The pre-commit hook verifies that all
three files exist and are filled in.

## Critical rules

- **File line limit**: no file over 1000 lines. Modularize at 800.
- **No scratch files in the repository root**: they belong in `temp/`.
- **Branch naming**: `(feature|fix|hotfix|chore|claude|codex|kiro|test)/<slug>`.
  Direct commits or pushes to `main`, `master` or `develop` are blocked.
- **No hardcoded secrets**: the secret scanner blocks the commit, and it is
  never skipped, not even under an emergency bypass.
- **Security audit**: isolate third-party downloads. From a trusted checkout,
  run `make security-file FILE=path` before opening, extracting or using them.
  Use `make security-staged` to preview the index. Do not run whole-repository
  antivirus scans. Only an `APPROVED` result from **Security Audit Gate** for the
  current candidate authorizes the security step. Require independent review of
  policy changes. See `docs/security-audit.md` for activation and limits.

## Optional memory

Engram is disabled by default. Do not require a memory session, daemon, quota,
manual capture or recovery step before development, commit, push, merge or deploy.
Use the repository's specs, reviewed changes and CI receipts for handoff. An
unavailable or disabled memory service is not a failed quality check, nor is it
a security approval. Never substitute an identity or bypass host restrictions.
Project settings do not change any host-managed memory policy. See README.md.

## Commands

| Command | Purpose |
|---|---|
| `make spec-new` | Create a feature branch with its spec artifacts |
| `make dev-check` | Run local quality gates before committing |
| `make test` | Run the test suite |
