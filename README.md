# IA-Framework: Spec-Kit & Quality Gate Harness

**IA-Framework** is a turnkey boilerplate that implements a professional, rigorous, and automated development workflow. It combines **Specification-Driven Development (Spec-Kit)** with strict **Quality Gate Harnesses** (Git Hooks + GitHub Actions CI) to enforce high-quality standards and protect codebases from agent drift, code bloat, and regression.

[Autonomous execution and behavioral evaluations](docs/autonomy.md) are opt-in. Run an approved task graph with bounded parallel workers, recover interrupted tasks from SQLite and prepare a local branch for review. Select Codex, Claude Code CLI, OpenCode V1/V2 or a trusted gateway per task/reviewer. Start with the [five-task offline example](examples/autonomy/demo.py). No background service is installed.

---

## 🚀 Key Features

*   **Specification-Driven Development (Spec-Kit):** Enforces that coding *only* begins after requirements, technical strategy, and task checklists are explicitly defined and placed in `specs/<slug>/`.
*   **AI Code Safeguards:** Blocks AI assistants from writing bloated code by enforcing a strict **1000-line limit** per single source file (warns at 800 lines).
*   **Strict Local Git Hooks:**
    *   Hard-blocks direct commits or pushes to protected branches (`main`, `master`, `develop`, etc.).
    *   Validates Git Flow branch naming conventions (`feature/`, `fix/`, `hotfix/`, `chore/`).
    *   Scans diffs for hardcoded secrets, api keys, and private tokens.
    *   Forces cleanup of temporary Python/shell scripts in the repository root.
*   **Lane-Based CI/CD Quality Gates:** GitHub Actions workflows that validate and deploy only what a change touches. A frontend-only change does not run the backend suite or restart the backend; a docs-only change deploys nothing. Lanes are declared in one JSON file.
*   **Incremental Security Audit:** A planner (`scripts/harness/security_audit.py`) reads the Git objects in each diff and selects only the scanners that change needs — Gitleaks for secrets across the commit range, ClamAV only for new binaries/archives/external files, OSV-Scanner for dependency inventories, Trivy for IaC config — with an OPA decision policy (`scripts/harness/security.rego`). It runs as a CI preflight before any project tests install dependencies, and as a staged-index check in the local pre-commit hook. (The former SonarQube and Security Audit Gate *jobs* were removed from CI — see [Incremental security audit](#incremental-security-audit).)
*   **Modern Web Guidance for Agents:** One command installs Google Chrome's up-to-date web platform guidance as an agent skill, with a wrapper that handles its Node requirement.
*   **Advanced Operations & Harness Suite:**
    *   **Nginx Upstream Linter:** Blocks IPv6 connection lottery hazards in proxy/upstream routing configurations (localhost loops).
    *   **Frontend SPA Smoke Tester:** Guarantees atomic deployment states, ensuring that all SPA routes are up and reference identical static bundle versions.
    *   **Database-Enum Integrity Checker:** Performs set checks between code Enums and raw database distinct records to avoid runtime data degradation.
    *   **Structured Incident & Hotfix Pipelines:** Standardizes emergency responses with automated backups, local testing gates, rollback tags, and incident documentation logs.
*   **Developer CLI API & Pre-Commit Config:** A clean `Makefile` and `.pre-commit-config.yaml` providing standard endpoints for all local quality gates and workflow tasks.

---

## 📁 Directory Structure

```text
.
├── .specify/                         # 🛠️ Spec-Kit templates & CLI scripts
│   ├── templates/                    # Markdown templates (Spec, Plan, Tasks)
│   └── scripts/bash/                 # Automation scripts for branches/validation
├── .claude/                          # 🤖 AI Agent Safeguards & Git Hooks
│   └── hooks/                        # Pre/Post hooks & hook wrappers
├── .github/workflows/                # 🔗 CI/CD pipeline quality gates
├── scripts/                          # ⏩ Custom project-specific validation & ops
│   ├── validation/                   # Architecture & Database-enum consistency validators
│   ├── harness/                      # CI lanes, incremental security audit planner/scanners, smoke checkers
│   ├── dev/                          # Developer tooling (Modern Web Guidance wrapper)
│   └── deployment/                   # Standard emergency hotfix & rollback scripts
├── temp/                             # 📂 Organized playground for scrap/logs
├── .pre-commit-config.yaml          # 🔗 Git pre-commit framework config
├── Makefile                          # Unified CLI commands for developers
├── install.sh                        # One-click interactive installer
├── CLAUDE.md                         # Reference project constitution for AI
├── AGENTS.md                         # Reference mirror for other AI assistants
└── README.md                         # This file
```

---

## ⚡ Quick Start & Installation

To integrate **IA-Framework** into any existing or new project:

1.  **Clone or Copy** the framework files into the root of your project repository.
2.  Run the **One-click Installer**:
    ```bash
    chmod +x install.sh
    ./install.sh
    ```
    This script will:
    *   Initialize Git (if not already done).
    *   Establish folders (`specs/`, `temp/`, `src/`, `tests/`, `scripts/`).
    *   Automatically bind local Git hooks to `.claude/hooks/git` using Git `core.hooksPath`.
    *   Populate the `.gitignore` with standard rules.
    *   Generate your `CLAUDE.md` and `AGENTS.md` constitution guidelines.

3.  Verify the installation:
    ```bash
    make help
    ```

---

## 🛠️ Developer Workflow

The framework implements a highly reliable TDD-like cycle powered by specifications:

### 1. Initialize a Feature
Run the following command to interactively create a new feature branch and pre-populate specification templates:
```bash
make spec-new
```
*   *Prompt example:* `001-user-login`
*   *Result:* Creates branch `feature/001-user-login` and initializes files:
    *   `specs/001-user-login/spec.md` (Product/Business specifications)
    *   `specs/001-user-login/plan.md` (Technical implementation plan)
    *   `specs/001-user-login/tasks.md` (Checklist to track implementation progress)

### 2. Design Phase
Document your business requirements in `spec.md`, design your architecture and dependencies in `plan.md`, and outline tasks in `tasks.md`.

### 3. Development Phase
Implement the code (e.g. in `src/`). Track progress by updating the `[ ]`, `[/]`, and `[x]` states inside `tasks.md`.

### 4. Local Validation Gate
Before committing, verify that your changes pass all local hooks:
```bash
make dev-check
```
*   This will check branch naming, verify that spec files exist, scan for secrets, run the Python architecture anti-pattern scanner, and block files that exceed 1000 lines.

### 5. Push & Pull Request
Push your branch and open a Pull Request. Require all applicable checks to pass on that revision before merging (the CI security preflight runs as part of them). The former final **Security Audit Gate** job no longer exists in the workflow; if you restore it with Sonar configured, follow the [activation checklist](docs/security-audit.md#activate-on-github) to enforce it in GitHub.

---

## Optional memory (Engram)

**Off by default.** Installation does not install Engram, start a daemon, configure
agents or create sessions. Without a local opt-in, spec creation, editing, commits
and pushes require no memory service. The Git push hook never invokes Engram or
checks a memory quota, even when optional capture is enabled. Existing branch,
specification, size, secret, test and CI controls remain in force.

The project integration only recognizes the repository-local Git boolean
`iaframework.engram`. Absent, invalid or false means disabled. Global preferences
do not opt a repository in. `make mem-check` is an optional diagnostic, not a
release requirement. When disabled it reports `DISABLED`, not a successful audit.
Do not enable the legacy capture scripts on a host that requires host-bound
identity unless that integration has been reviewed for compatibility.

The CI workflow continues to emit its `ci-outcome` artifact without writing to
any memory service. No existing records, host registration settings, other projects
or system services are deleted or changed by this policy.

---

## ⏩ Operations & Emergency Procedures

IA-Framework comes preloaded with production-tested developer operations scripts.

### 📊 Database-Code Enum Validation
To check database record consistency vs. code Enum classes, run:
```bash
make validate-enums
```
This runs `scripts/validation/validate_enums.py`, which computes exact set differences and suggests updates before discrepancies cause validation crashes.

### 🌐 Nginx Config Upstream Linter
To verify active Nginx sites and prevent the IPv6/IPv4 localhost connection lottery bug, run:
```bash
make lint-nginx
```
This runs `scripts/harness/lint_nginx.sh` to parse configs and enforce explicit IP targets (`127.0.0.1`).

### 📦 Frontend SPA Smoke Testing
To run an automated post-deploy smoke test checking route status and JS chunk versions compatibility (atomic checks), run:
```bash
make smoke-test
```
This runs `scripts/harness/smoke_test_frontend.sh`. You can configure it by setting environment variables:
```bash
BASE_URL=https://myprodapp.com ROUTES="/ /dashboard /admin" make smoke-test
```

### 🚨 Structured Production Emergency Hotfix
When production is down and normal staging review stages must be bypassed, run:
```bash
make hotfix
```
This will run the interactive hotfix initializer `scripts/deployment/emergency_hotfix.sh crear`:
1.  **Safety Snapshots:** Saves dirty changes into `temp/backup/`.
2.  **Incident Documentation:** Creates a post-mortem Markdown template in `temp/emergency_logs/` so that fixes are documented.
3.  **Emergency Validation:** Run `scripts/deployment/emergency_hotfix.sh validar` to run local tests.
4.  **Bypass Action:** Run `scripts/deployment/emergency_hotfix.sh aplicar` to commit/push the fix under the emergency bypass. The bypass is written to `temp/.harness_emergency` with a 2-hour TTL so the git hooks — which run as separate processes — actually observe it. It suspends workflow gates only; secret scanning and file-size limits remain enforced.
5.  **Re-arm:** Run `make emergency-clear` once the incident is closed to restore every quality gate.

### ⏪ Atomic Local & Git Rollback
If a hotfix or deploy causes unforeseen regressions, run:
```bash
make rollback
```
This runs `scripts/deployment/rollback.sh list` to display all git rollback safety tags and local snapshots.
To apply a rollback, execute:
```bash
./scripts/deployment/rollback.sh apply <tag_or_patch_file>
```
This safely reverts files while capturing a safety backup of your current state.

---

## 🛤️ Lane-Based CI

A pipeline that runs everything on every change gets slow, and a slow pipeline gets bypassed. This one runs each check once, only where it applies.

`scripts/harness/ci_lanes.py` reads the changed files and the lanes declared in `scripts/harness/lanes.json`. Each change also gets the incremental security preflight (scanner selection and input inspection, before project dependencies are installed). There is no final OPA verdict job in CI anymore — it and the SonarQube job were removed (see below). The additional CI work is:

| Change touches | CI runs | Deploy flags |
|---|---|---|
| `frontend/` | Frontend build + tests | `--frontend` |
| `src/` or anything unclassified | Backend tests | `--backend` |
| Only `tests/` | The lane's tests | none |
| Only docs, specs, agent config | Conventions | none |
| The workflow or the lane config | Every lane | none |

An unclassified path falls into the default lane. A pipeline change selects every lane. Without a reliable diff the standalone classifier selects all lanes and returns `--all` for deploy, and the security preflight reports incomplete evidence instead of a clean scope. Never use deploy flags as authorization.

```bash
make lanes                 # which lanes does my branch touch?
make lanes BASE=origin/develop
```

### Incremental security audit

Security scope is independent of the product lanes: a PDF dropped in `docs/` needs
antivirus even though it has no lane, while an ordinary text change never starts
ClamAV. The planner (`scripts/harness/security_audit.py`, scope configured in
`scripts/harness/lanes.json`) reads the Git objects in the diff — not mutable
working-tree copies — and selects only what the change needs:

*   **Gitleaks** — secrets scan across the whole commit range, including
    intermediate commits; default rules, empty ignore file, redacted output.
*   **ClamAV** — only for new/modified binaries, archives, active documents and
    files under external directories (`downloads/`, `vendor/`, …). Encrypted
    archives, oversized inputs and stale signatures are *not* clean. Successful
    results are cached by content hash for up to 24 h.
*   **OSV-Scanner** — changed dependency locks/manifests (plus sibling locks),
    matched offline against local ecosystem bundles. A reported match blocks,
    even if it predated the change.
*   **Trivy config** — changed Dockerfile/Containerfile and Terraform inputs;
    HIGH/CRITICAL findings block.
*   **Independent review** — changes to the controls themselves (agents,
    automation, policy under `scripts/harness/`) require a non-author reviewer;
    the decision rules live in `scripts/harness/security.rego` with contract
    tests in `tests/harness/security_test.rego`.

Output is limited to scope counts, states and fixed reason codes — never file
contents or raw reports. Exit codes: `0` clean, `1` detection, `2` incomplete
evidence (missing history, tools, locks or stale data never counts as a pass).

Where it runs today:

*   **CI preflight** — the `changes` job in `ci-quality-gate.yml` plans and scans
    the PR range *before* any project tests install dependencies.
*   **Local pre-commit hook** — evaluates the actual Git index (`security_audit
    staged`), plus a hardcoded-credentials scan that not even the emergency
    bypass skips. `install.sh` only links these hooks; it does not run Sonar.
*   **On demand** — the `make` targets below.

> **Status of the old blocking gates:** the `SonarQube Quality Gate` and
> `Security Audit Gate` CI *jobs* were removed from the workflow. Sonar failed
> closed (`INCOMPLETE`) on every run because the `SONAR_HOST_URL`/`SONAR_TOKEN`
> secrets are not configured, and the OPA security verdict depended on Sonar
> (plus a first-install bootstrap review), so it cascaded to `INCOMPLETE` too.
> The scanner tooling, policy and tests above remain in the repo for local use;
> [security audit operations](docs/security-audit.md) describes how to activate
> the full gate, GitHub branch protection included, once Sonar is configured.

```bash
make security-staged                     # preview the index, no scanners
make security-plan BASE=origin/main      # preview committed changes
make security-file FILE=downloads/item  # check a download before use
make security-audit BASE=origin/main     # local scanner results, not merge approval
```

See [security audit operations](docs/security-audit.md) for dependencies, policy
and cache behavior. This does not change system DNS, and `security-audit`
local results are a diagnosis — not a merge approval.

### Adapting the lanes

Edit `scripts/harness/lanes.json`. Each lane has a `name`, the path prefixes that belong to it, and the flags your deploy script takes for it. Mark one lane as `default` to catch unclassified paths. Add a job to `.github/workflows/ci-quality-gate.yml` with `if: needs.changes.outputs.<lane> == 'true'` for each new lane.

### Deploying by lane

The framework ships no deploy job. Make yours depend on a successful CI run for the exact revision being deployed. (Do not gate on the former `security-audit` OPA verdict job: it was removed from the workflow — see the status note above.) Only then compute the flags from the pushed range and pass them to your script:

```yaml
- id: lanes
  run: >-
    python3 scripts/harness/ci_lanes.py --mode deploy
    --base "${{ github.event.before }}" --head "${{ github.sha }}"
- if: steps.lanes.outputs.flags != ''
  run: ./deploy.sh ${{ steps.lanes.outputs.flags }}
```

### Test efficiency

*   **One check, once.** Locally, run what you touched. In CI, the full suite of each touched lane runs a single time and also produces the coverage report.
*   **Coverage on new code: 80%.** The reference gate is in `infra/sonarqube/quality-gate.json`. It evaluates new code only; apply it in your SonarQube server.
*   **Tests never deploy.** A change under `tests/` is validated but restarts nothing.

---

## 🌐 Modern Web Guidance

For projects with a web UI. Models learn the web as it was at training time; [Modern Web Guidance](https://github.com/GoogleChrome/modern-web-guidance) gives agents current practice for dialogs, forms, tables, accessibility, dark mode, animation and performance.

```bash
make web-guidance                                   # install the skill for your agents
scripts/dev/mwg.sh search "light dismiss dialog"    # find a guide
scripts/dev/mwg.sh retrieve "dialog"                # read it
scripts/dev/mwg.sh legacy-scan frontend/src --json  # find legacy patterns
```

The CLI requires Node 22 or newer. `scripts/dev/mwg.sh` picks a compatible Node (the active one, or the newest installed through nvm) without touching the version your project pins, and keeps the CLI's telemetry off. The usage rules for agents are in `CLAUDE.md` / `AGENTS.md`.

---

## 📊 SonarQube Quality Gate

**IA-Framework** ships a **SonarQube Quality Gate** integration (reference gate in `infra/sonarqube/quality-gate.json`, `sonar-project.properties`, `sonar_local.sh`) to measure bugs, code smells, vulnerabilities, security hotspots, and unit test coverage. It currently runs **locally and on demand only** — the CI job was removed from the workflow (see below).

### 🛡️ Remote Quality Gate (CI) — currently disabled
`.github/workflows/ci-quality-gate.yml` no longer runs SonarQube: without the `SONAR_HOST_URL`/`SONAR_TOKEN` GitHub secrets configured, the job failed closed (`INCOMPLETE`) on every run and cascaded into the Security Audit Gate, so both jobs were removed from the workflow. CI is green without Sonar secrets. To re-enable it: configure both secrets, restore a `sonar` job that requires the SonarQube action to return `PASSED`, and apply the reference gate in `infra/sonarqube/quality-gate.json` (80% coverage on new code) to your SonarQube server.

### 💻 Local Quality Gate (Developer Sandbox, optional)
SonarQube locally is manual and on-demand — `install.sh` and CI do not run it, and a missing token only affects this command, nothing else. Run it when you have a SonarQube server and token (`SONAR_TOKEN` in `.env.local` or the environment; `sonar_local.sh` exits with an error if it is unset):
```bash
make sonar-check
```
This command runs:
1.  **Test Coverage Collection:** Executes tests generating `coverage.xml`.
2.  **Local Sonar Scan:** Triggers a Dockerized `sonar-scanner-cli` to analyze source files and publish metrics locally or to a shared SonarQube server.
3.  **Project Status API Poll:** Queries the SonarQube project status API to check if it's `OK` or `ERROR`.
4.  **Error Diagnostics:** Prints a colorized report displaying failed conditions, code issues, severity, and files with uncovered code.

To customize Sonar scanner properties (e.g. project name, file inclusions/exclusions, source path), edit `sonar-project.properties` in your repository root.

---

## 📄 License

This framework is open-source software licensed under the [MIT License](LICENSE).
