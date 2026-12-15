#!/usr/bin/env bash
# Ephemeral GitHub-hosted Linux/x64 runners only. No install or network from hooks.
set -euo pipefail
[[ "$GITHUB_ACTIONS" == true && "$RUNNER_ENVIRONMENT" == github-hosted &&
   "$RUNNER_OS" == Linux && "$RUNNER_ARCH" == X64 ]]
tools="$(mktemp -d "$RUNNER_TEMP/ia-tools.XXXXXXXX")"
echo "$tools" >> "$GITHUB_PATH"
cd "$tools"

binary() {
    local name="$1" url="$2" digest="$3"
    curl --proto '=https' --proto-redir '=https' --max-time 120 --retry 2 -fsSL \
        "https://github.com/$url" -o download
    printf '%s  download\n' "$digest" | sha256sum --check --status -
    if [[ "$url" == *.tar.gz ]]; then
        tar -xzOf download "$name" > "$name"
    else
        mv download "$name"
    fi
    chmod 700 "$name"
}

case "$1" in
  verdict)
    binary opa open-policy-agent/opa/releases/download/v1.23.2/opa_linux_amd64_static \
        287fd4055e516c612d6beaf04d29413cdea2c3bcbac57d8e0b385f83ec025c5b
    ;;
  preflight)
    binary gitleaks gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz \
        551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
    if [[ "$NEED_DEPS" == true ]]; then
        binary osv-scanner google/osv-scanner/releases/download/v2.7.1/osv-scanner_linux_amd64 \
            fb7dab19a8bd9bbe5c3189f09d4b7ee1820c9553a23bac202648a56efd2f6ee8
    fi
    if [[ "$NEED_IAC" == true ]]; then
        binary trivy aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-64bit.tar.gz \
            c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6
    fi
    if [[ "$NEED_AV" == true ]]; then
        # Ubuntu's signed packages. Freshclam loads the official signed databases.
        sudo apt-get -qq update
        sudo apt-get -qq install -y --no-install-recommends clamav
        sudo systemctl stop clamav-freshclam.service
        sudo freshclam --quiet
    fi
    ;;
  *) exit 2 ;;
esac
