#!/usr/bin/env bash
# Opt in per repository only. No environment/global preference, project files,
# server probe, store access or session creation. Missing/invalid means off.
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" || exit 1
value="$(git -C "$root" config --local --no-includes --bool --get iaframework.engram 2>/dev/null)" || exit 1
[[ "$value" == true ]]
