#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Local KA stage3 controller helper, AI-assisted. Only the owner launches guests.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
export PYTHONDONTWRITEBYTECODE=1
if [[ ${1:-} == run ]]; then
    if ! [[ /proc/$$/fd/9 -ef "$HOME/.cache/kernadapt-proj63/host-heavy.lock" ]] || ! flock -n 9; then
        echo 'run requires the controller host-heavy.lock on fd 9' >&2
        exit 75
    fi
fi
exec python3 -B -u pressure.py "$@"
