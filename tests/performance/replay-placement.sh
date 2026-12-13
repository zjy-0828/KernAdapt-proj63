#!/usr/bin/env bash
set -eu
root=$(cd "$(dirname "$0")/../.." && pwd)
audit=${AUDIT:-$root/tests/proj63/pi-completion/rq-sqlite-audit.py}
for block in "$root"/log/negative/sqlite-affinity/block-*; do
    load=busy
    [[ $block == *spare* ]] && load=spare
    echo "${block##*/}"
    python3 "$audit" "$block" "$load" --bg 2,3
    if result=$(python3 "$audit" "$block" "$load" 2>&1); then
        echo "Unexpected placement acceptance" >&2
        exit 1
    fi
    [[ $result == *"scheduling state or placement"* ]]
    echo "Default CPU2 protocol rejects the CPU2,3 recording"
done
