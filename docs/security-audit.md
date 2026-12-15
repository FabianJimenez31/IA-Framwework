# Incremental security audit

**Require a decision on each change, not an antivirus scan of every checkout.** The
existing CI lanes still select tests and deployments. Security scope is independent:
a PDF in `docs/` needs antivirus even though it has no product lane.

## Before use, commit and merge

| When | Operation | What it establishes |
|---|---|---|
| Before opening, extracting or using a new download | From a trusted checkout: `make security-file FILE=path` | ClamAV checked these bytes, regardless of name. Not proof of provenance. |
| Before committing | `make security-staged` | Preview only. The installed pre-commit hook evaluates the actual Git index and checks risky objects, even during an emergency. |
| Before pushing | `make security-plan BASE=origin/main` | Preview the committed diff. The base ref must exist locally. |
| Optional local diagnosis | `make security-audit BASE=origin/main` | Scanner results for committed changes, not uncommitted edits or CI approval. |
| Pull request or protected-branch push | **Security Audit Gate** | OPA checks the revision, scanner receipts, conventions, selected tests, required Sonar and review. Only `APPROVED` exits successfully. |

The file command is explicit: it does not intercept browser downloads, shell commands,
package managers or files an agent already opened. Keep untrusted files isolated.
Verify publisher and integrity independently. Recheck changed bytes. Do not upload
private samples to public analysis services. DNS filtering (e.g. Quad9) belongs to the
runner or network operator; this workflow neither modifies DNS nor counts it as a scan.

## Selection and evidence

The planner reads the Git objects in the diff, not mutable copies on disk. Deletions
still affect test lanes, review and history scanning. Security settings live alongside
the product lanes in `scripts/harness/lanes.json`. In CI the applicable scanners run
in parallel before the product jobs install dependencies or run project tests.

- **Gitleaks:** scan the commit range, including intermediate commits. Use default
  rules, an empty ignore file and redacted output. This is not a historical baseline.
- **ClamAV:** inspect new or modified binaries (including non-UTF-8, NUL or recognized
  headers), archives, active documents and files under external directories. An
  ordinary text change outside these categories never even requests the AV version.
  Batch unique inputs once; encrypted archives, exceeded limits and missing or stale
  signatures are not clean. Keep signatures up to date with FreshClam (maximum 72 h).
- **OSV-Scanner:** use local ecosystem bundles, including malicious-package records
  where available. Inspect changed supported locks, sibling locks for changed
  manifests and `requirements*.txt`. CI downloads public databases into a new
  directory for offline matching; no private package lookup. A reported match blocks,
  even if it predated the change. For CVE matches, aggregate [CISA KEV](https://github.com/cisagov/kev-data)
  counts and [FIRST EPSS](https://www.first.org/epss/data.html) scores from bulk feeds
  when available. Unknown enrichment is `null`, not zero. It never waives a finding.
- **Trivy config:** evaluate changed Dockerfile/Containerfile and Terraform inputs
  using built-in checks; HIGH and CRITICAL findings block. This is not a full
  Terraform graph, container build or image scan. Validate built images separately
  before deployment in projects producing them.
- **Review:** changes to agents, automation or the policy require a non-author
  GitHub user with OWNER, MEMBER or COLLABORATOR association to approve the exact
  PR head. Outstanding requests for changes from such reviewers prevent approval.
  On a push the commit must map to one merged PR for that branch if review applies.

The command prints only scope counts, states, fixed reason codes, aggregate priority
and a revision, not file contents, matches or raw reports. Exit codes for the Python
CLI are 0 for a successful operation, 1 for a detection and 2 for incomplete evidence.
Make wraps nonzero codes. `PLANNED` is a preview. `NOT_APPLICABLE` only counts for a
tool the planner did not require. A local `PASSED` is never the final verdict.

Missing Git history, symlinks, submodules, unresolved LFS pointers, unreadable
reports, missing required tools, missing resolved inventories or stale data stop
the relevant operation. Limits: 10 MiB per input, 64 MiB per batch, 4096 paths
including companions and 256 dependency/IaC inputs. Split oversized changes or use
an independently reviewed artifact process. Do not ignore a failing gate.

## Local requirements and cache

Planning uses Git and Python 3.9+ standard library, no network. The file check only
needs `clamscan` and fresh official signatures. For a local range audit install
Gitleaks plus only the applicable scanners on PATH. Reference versions and
Linux x64 checksums are in `scripts/harness/security_tools.sh`. That installer is
for GitHub-hosted runners only, not developer machines.

- Only successful AV results are reusable for up to 24 h in
  `~/.cache/ia-framework/av-v1/`. Keys bind the SHA-256 of the bytes, engine and
  signature version, scanner code, classification and policy. Markers do not
  contain input paths or samples. CI never imports local results.
- Preload [OSV offline data](https://google.github.io/osv-scanner/usage/offline-mode/)
  under `$OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY` (default for the harness:
  `~/.cache/ia-framework/osv`), e.g. `osv-scalibr/PyPI/all.zip`. The file must be
  present and refreshed in the last 48 h. Optional local feeds:
  `~/.cache/ia-framework/feeds/{kev.json,epss.csv.gz}`.
- Use exact versions and supported lock formats. A scanner cannot prove the lock
  represents every dependency; enforce lock consistency in your build. The example
  frontend uses `npm ci` with a committed `package-lock.json`. Adapt the install
  step for other managers. Configure new file types and ecosystems explicitly.
- No local antivirus daemon, scheduled full scans, DNS changes, cloud writes or
  production requests are required. Unchanged dependencies need separate periodic
  monitoring for newly published advisories.

## Activate on GitHub

1. Review the initial installation outside the proposed workflow. It has to use
   candidate code once when the base lacks this policy; a workflow cannot secure
   its own bootstrap. Subsequent runs select the base revision's planner, tools
   and decision rules while testing proposed policy changes separately. Protect
   workflow and policy paths with required owner review or an organization-managed
   required workflow. A check name alone cannot prevent changes to its definition.
2. Use ephemeral GitHub-hosted Linux x64 runners. Permit release downloads over HTTPS.
   The harness checks pinned release digests; signed Ubuntu packages and FreshClam
   are provisioned only when AV is selected. No package installation in local hooks.
3. Configure the Sonar project, source roots, test reports, existing new-code gate
   (80% coverage), `SONAR_TOKEN` and `SONAR_HOST_URL`. Do not give secret access to
   untrusted forks. Missing required Sonar evidence is `INCOMPLETE`, not a pass.
4. Test a normal PR, a risky fixture and a policy change. If approval arrives after
   the gate, re-run failed jobs on the same revision. Protect branches against direct
   pushes, dismiss stale reviews, and require **Security Audit Gate** from GitHub
   Actions alongside existing required checks. Check the **actual** final run, not
   just YAML validation or the memory artifact. No branch settings change on install.
5. Make downstream deployments depend on the approved revision. To roll back, use a
   reviewed revert PR and coordinate the required check with the branch administrator.
   Never turn missing evidence into a successful check.

## Maintenance checks

Run the harness tests with `pytest tests/harness`, validate workflows with
`actionlint`, and verify the rules with
`opa test --fail-on-empty scripts/harness/security.rego tests/harness/security_test.rego`.
Use inert fixtures for local testing. The policy checks results, not business behavior;
runtime validation remains a separate release responsibility.
