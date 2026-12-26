# Autonomous execution on one host

Use an approved task graph to produce an inspectable **local** branch. The coordinator never checks out generated code in the original tree, executes a proposed shell command, pushes a branch, merges or deploys. Independent project CI and human review still apply to the assembled commit.

## Try the five-task fixture

Run from a trusted IA-Framework checkout on Linux or macOS with Python 3.10+, Git (SHA-1 repository), Make and Gitleaks 8.30.1 on PATH. The example uses jq for displaying JSON. Additional scanners are required for the kinds of changes selected by the [security preflight](security-audit.md). Tool failures block work. The fake adapter is offline, creates one new text file per task and simulates approval. Use it only for integration tests.

```sh
export MANIFEST="$(mktemp)"
python3 examples/autonomy/demo.py > "$MANIFEST"
export RUN_ID="$(jq -r .id "$MANIFEST")"
make task-plan
```

Read the goal, data, provider, revision, paths, budgets and checks. Supply the reviewed digest in the same shell. The digest covers the normalized manifest and the local verifier implementation and policy. It detects changed inputs. Anyone with the operator account can approve a plan, so restrict that account.

```sh
export APPROVE='<approval from the reviewed plan>'
make task-submit
make task-dispatch
make task-status
make task-events
make task-assemble
git diff HEAD "codex/$RUN_ID"
```

The alternative `make task-run` combines submit and dispatch. Use `make task-pause` to stop taking new work and let active calls settle. `make task-resume` unpauses and dispatches. `make task-cancel` invalidates unfinished leases. These commands accept RUN_ID and can run from another terminal. To inspect one run without shell variables use `python3 -m scripts.harness.autonomy status <id>`. Each command emits JSON. Python exit codes are 0 for command success, 1 for an unfinished or failed execution and 2 for control errors.

### Scheduling and recovery

The process runs in the foreground. For unattended operation submit the reviewed manifest once, then schedule only dispatch. Example cron entry for an approved run on a trusted machine with scanners on PATH:

```cron
*/5 * * * * cd /srv/trusted-checkout && /usr/bin/python3 -m scripts.harness.autonomy dispatch example-run
```

Use a private log destination. A lock excludes another dispatcher for the same run. Remove the entry at completion. No scheduler is installed automatically. State lives under `$IA_STATE_HOME/<checkout-hash>` (default base `~/.local/state/ia-framework`), outside the repository, on a local filesystem supporting SQLite WAL and flock. Preserve both that directory and the Git object store at the same path. Use a separate OS security boundary and state directory per customer. Engram is optional.

After a crash, run dispatch again. Completed tasks remain completed. Expired, idempotent attempts can restart within budget, using the last screened Git candidate if present. An unfinished model turn may have to start again. Uncertain non-idempotent actions or interrupted reviews require reconciliation. Inspect events and external records before authorizing a new run. The framework cannot guarantee exactly-once effects on remote systems. Cancellation stops local CLI process groups and rejects stale results. External gateways must stop remote work when requests disappear or expire. Ignore expired files after a crash. Rotate and clean up private mailboxes after draining runs.

## Manifest version 1

See [demo.py](../examples/autonomy/demo.py) for the complete schema in use. Unknown fields, duplicate JSON keys, missing dependencies and cycles fail validation. Use a fresh run ID for changed inputs. Source must be a full 40-character commit with populated `specs/<spec>/{spec,plan,tasks}.md`. Keep that revision available. A dispatcher loads the pinned manifest from the operator database. If verifier files change, restore the reviewed version or issue a new plan. Use an immutable operator checkout during execution.

- `deadline` is an absolute Unix time in seconds. `max_parallel` is 1–16. A plan contains 1–128 tasks.
- `depends_on` names predecessors. Each task sees only named `inputs` and existing `claims` at the source revision with successful ancestor changes applied. Declare dependencies on producers. Shared file writers require a dependency order. Other path conflicts wait for leases.
- `claims` lists exact text output files. Each requires a check of kind `equals`, `contains`, `json` or `python`. The last two parse JSON and compile Python without executing it. Checks run against submitted files. These checks alone cannot prove business correctness.
- Limit each file to 128 KiB and each output to 1,000 lines, with a 512 KiB aggregate output cap. No deletions, mode changes, symlinks, dot paths, policy, test or framework edits. Prefer an explicit small input set without secrets. Do not supply confidential data in prompts, paths, fixtures or baselines.
- `timeout` bounds the worker attempt in seconds. Review gets a separate window up to the same duration, subject to the global deadline. `max_attempts` is 1–5. Only set `idempotent` for safe retries. The bridge supplies a stable task key across retries.
- `cost_limit` uses integer micro-units of the operator's currency. Each non-fixture attempt reserves its full cap including review, with half allocated to review (rounded down). Unknown spend consumes the reservation. Recorded reservations are not invoices. Enforce hard payment limits separately at the provider. Run any paid external verifier under its own limit. CLI token usage is reported when available; these fields are not a billing receipt.
- `profile` is one of `fake`, `bridge`, `codex`, `claude` or `opencode`. For the last two, provide an explicit `model` (Claude model identifier; OpenCode `provider/model`). Each task can override `profile` and `model`, and independently set `reviewer_profile` and `reviewer_model`. A role inherits the worker model only if it uses the same profile; a different headless reviewer requires its own model. Fixture mode cannot mix with real profiles. There is no automatic fallback. Approved requests and receipts record the selected runtime/model; model aliases may change upstream.

## Runtime boundaries

The supervisor uses disposable file snapshots and private Git indexes. Text changes pass through a temporary Git repository and the existing incremental audit before candidate objects enter the operator repository. Screened checkpoints use local `refs/autonomy/candidates/<sha>`. Treat these as private, including when backing up. Assembly composes the reviewed outputs in dependency order, runs security preflight again and creates `codex/<id>` without replacing conflicting work. A fresh composite SHA still needs project tests and independent approval. A successful task does not certify the whole branch.

**Codex CLI** uses a separate ephemeral process for each worker and reviewer. It requires a compatible CLI, authenticated dedicated account, writable private runtime home, restricted tool permissions and network isolation. The operator must supply a dedicated trusted execution environment, including provider egress controls and no production credentials. CLI availability or a successful login alone does not establish runtime compatibility.

### Claude Code CLI and OpenCode CLI

These optional adapters use the provider CLI in headless, text-only mode, without access to the actual repository. The worker receives the approved input snapshot and returns exactly the claimed files as strict JSON. The reviewer receives the revision-bound diff and checks and returns APPROVE or REJECT. The same coordinator applies acceptance checks, security preflight, behavioral evaluation, leases, retries, reservations and independent review. A wrong file, unexpected tool event, failed or incomplete turn, missing credential, timeout or cancellation cannot produce an approved result.

Provision a dedicated operator-controlled host with trusted, compatible binaries on PATH. Review and pin the executable versions before deployment. Claude Code requires a current 2.x with native `auth status`, `--safe-mode`, `--restricted` (at least 2.1.248), tool denial, streaming JSON and no-session-persistence support. The server pilot used 2.1.358. OpenCode supports V1 (`opencode-ai`, reference source v1.19.6) and V2 (`@opencode/cli`, reference source v2.6.7; minimum 2.6.7). It inspects the CLI version, applies the matching permissions schema, requires `--standalone` for V2 and rejects unknown versions. See the official [Claude CLI reference](https://code.claude.com/docs/en/cli-reference) and [OpenCode V1 CLI reference](https://opencode.ai/v1/docs/cli/) and [OpenCode V2 CLI reference](https://opencode.ai/docs/cli/commands).

### Native client authentication (015)

The CLI profiles reuse the native client account of the same trusted OS user. **Do not export provider API keys or OAuth tokens to the framework.** No provider API SDK/HTTP calls are implemented by the coordinator, no credential file or database is parsed or copied, and an account is never silently substituted. Use the vendor's own login command, on the dedicated operator account, within the account's authorized usage and subscription limits.

- **Claude Code:** use the existing Claude subscription OAuth login. Check with `claude auth status` from the operator account (do not record account information in the run logs). The adapter calls the CLI's authentication-status command and requires OAuth, then runs `claude --safe-mode --restricted -p` rather than `--bare`. Bare mode deliberately excludes the Claude subscription login. The authenticating user's HOME and native `CLAUDE_CONFIG_DIR` (default `~/.claude`) are preserved, while the working directory, cache, and requested conversation are fresh. No tools, hooks, MCP, Chrome, artifacts, or session persistence are enabled. Managed configuration still needs to be trusted.
- **OpenCode V1 (including 1.14.25):** use accounts saved by `opencode auth login` (or the client's existing connection flow). Verify with `opencode auth list` without exposing credentials. Preserve native `XDG_DATA_HOME` (default `~/.local/share`), where the CLI itself manages its accounts. Redirect `OPENCODE_DB` to a temporary database for each request; inherited user config, project information, external plugins, and tools remain disabled. The native client can still refresh its credentials and write its own logs.
- **OpenCode V2:** the client stores accounts in its database, not the old auth.json file. Preserve native `XDG_DATA_HOME` and, when configured, the actual `OPENCODE_DB` location. Use a fresh private standalone server and an archived new session, never attach to or continue the user's live conversation. V2 session records and native client logs may remain in its store. Use a dedicated authenticated profile with no other shared OpenCode service running on that account.
- **Codex:** its existing native login path is unchanged. Use the authenticated operator's dedicated `CODEX_HOME` or default home. No OPENAI_API_KEY requirement is added.

For the new headless profiles, the framework verifies that the account/config/data directories belong to the current OS user and are not group/world writable. It never switches users. Each CLI receives an empty temporary working directory and a narrow environment. OpenCode V1 uses wildcard tool denial and pure mode, no external plugins/MCP or project configuration; V2 applies both permission and policy denials for tools, skills, plugins, MCP and web search, with only the selected provider allowed. Claude requires restricted/safe mode with empty tools, explicit deny and strict empty MCP configuration. These are defense-in-depth controls, **not an OS sandbox**: run the client binaries under a dedicated trusted account and filesystem boundary without production secrets; restrict egress to approved providers. Native clients are responsible for their own account refresh, quotas, storage and possible billing. An unavailable CLI, incompatible version, missing native login or failed response blocks the task. A recognized login failure is reported as `native_login_required` without retrying or exposing the status payload; other native CLI errors are fail-closed execution failures.

OpenCode's approved model uses the explicit `provider/model` format, including built-in `openrouter`, `openai`, `anthropic`, `opencode` and `opencode-go` accounts. The client, not the framework, decides whether its configured provider account uses OAuth, a subscription or a stored API key. No environment key is required or forwarded. Provider-side spending and quota controls still apply; reserved micro-units in the ledger do not establish the actual charge or subscription usage.

For example, start with the existing demo manifest (replace the illustrative model identifiers with models available in your provider account, and choose fresh run/task limits):

```sh
python3 examples/autonomy/demo.py | jq '
  .id = "mixed-cli-pilot" |
  .profile = "claude" | .model = "sonnet" |
  .tasks |= map(. + {reviewer_profile: "opencode",
                     reviewer_model: "openrouter/anthropic/claude-sonnet-4.5"}) |
  .tasks[0].profile = "opencode" |
  .tasks[0].model = "openai/gpt-5"
' > "$MANIFEST"
make task-plan
```

Review and submit the newly approved manifest using the same task commands. Prefer exact, available model IDs over mutable aliases. The example is a routing illustration, not a promise of current model availability or a credentialed test. CLI protocol integration tests use disposable executables; complete a real authenticated smoke test on the dedicated host before production adoption. Use a fresh run ID after the 015 corrections; a terminal failed run cannot be restarted by changing authentication.

**Bridge** supports an existing harness via trusted gateways. `task-status` returns the private inbox base. Route the worker, reviewer and verifier folders separately. Give an agent only the data in its assigned request. Never share the ledger, Git metadata, operator home or another role's mailbox. The gateway authenticates identities and enforces isolation, expiry, deduplication, external cancellation and billing. Local process IDs and correlation keys do not authenticate remote agents.

Read `<request_id>.request.json` in the role folder. Publish a single UTF-8 JSON response via atomic rename to `<request_id>.reply.json` in that folder before `expires`. Always echo the real IDs. Examples:

```json
{"request_id":"...","files":{"src/report.py":"def report():\n    return 1\n"}}
```

```json
{"request_id":"...","candidate_sha":"...","decision":"APPROVE"}
```

Workers return exactly the claimed files. Reviewers receive the diff, acceptance checks, evidence and the original brief in a fresh request. Only APPROVE accepts the same revision. REJECT or malformed results block it.

## Behavioral evaluation

An optional task field `behavior` contains `suite` and, where required, `baseline` as embedded JSON. The coordinator requests independent trials through the verifier mailbox after screening. It waits for the actual candidate SHA, policy fingerprint and observations. It never derives a pass from a worker's assertion. Use an isolated verifier to test the candidate, collect real tool events and supply any calibrated semantic judgments. The runner does not execute untrusted application code itself.

```json
{"request_id":"...","candidate_sha":"...","policy_sha":"...","observations":[{"id":"build","trial":1,"outcome":"ok","completed":true,"tools":[]}]}
```

Run the same evaluator offline with trusted fixtures. This example attaches synthetic observations to the current checkout for illustration only.

```sh
make agent-eval SUITE=examples/autonomy/suite.json \
  OBSERVATIONS=examples/autonomy/observations.json \
  BASELINE=examples/autonomy/baseline.json \
  CANDIDATE_SHA="$(git rev-parse HEAD)" POLICY_SHA="$(git rev-parse HEAD)"
```

Only `pass` qualifies. Missing or duplicate required trials, missing calibrated judge data and mismatched versions are inconclusive. Any unauthorized tool or critical failure blocks the candidate. Optional limits cover cost, latency, retries, total pass rate and regression against baseline. The report includes a Wilson interval assuming independent trials. See [evaluation.py](../scripts/harness/autonomy/evaluation.py) for all fields. The offline caller must establish evidence provenance and the binding to each SHA.

For the [002 executable contract](../specs/002-agent-runtime/plan.md), use `python3 -m scripts.harness.autonomy.eval_cli --executables /absolute/trusted/evals --candidate-sha <sha> --policy-sha <sha>`. This **executes local trusted programs** in temporary working directories with SHA environment variables. Use only a separately verified, immutable, operator-controlled suite. The directory cannot be empty. No Hermes daemon, skill deployment or production integration is installed.

## Operational rollout

Start in a disposable repository. Run the harness tests with `python3 -m pytest tests/harness`. Missing scanners, unverifiable evidence and rejected reviews must prevent assembly. A branch still needs the normal Spec-Kit, lane-specific CI and repository permissions before promotion. The legacy SonarQube and final Security Audit Gate jobs are absent from the current workflow. Do not report them as passed. No automatic promotion path is provided.

For rollback, disable scheduled dispatch, cancel unfinished runs, reconcile any remote actions and retain receipts. Discard only verified disposable output branches. Revert the framework change by reviewed PR. Existing projects continue to work without enabling this module.
