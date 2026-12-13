#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
args=()
if [[ -n ${QEMU_LAB:-} ]]; then args+=(--lab "$QEMU_LAB"); fi
if [[ -n ${MIXED_INITRD:-} ]]; then args+=(--initrd "$MIXED_INITRD"); fi
exec python3 -B envr/qemu/mixed.py "${MIXED_BUILD:-${WORK:?set WORK or MIXED_BUILD}/job/build-11}" "$(mktemp -d -t mixed.XXXXXXXX)/run" "${args[@]}"
