#!/usr/bin/env bash
set -eu
root=$(cd "$(dirname "$0")/../.." && pwd)
audit=${AUDIT:-$root/tests/proj63/pi-completion/rq-sqlite-audit.py}
python3 - "$root/evidence/log/negative/sqlite-affinity" <<'CHECK'
import json, sys
from pathlib import Path
base = Path(sys.argv[1])
orders = {f"block-{order}-{load}-on-affinity":order for order in ("ef","fe") for load in ("busy","spare")}
if set(orders) != {d.name for d in base.glob("block-*")}:
    raise ValueError("need all four SQLite blocks")
for name, order in orders.items():
    folder = base / name
    if json.loads((folder/"plan.json").read_text())["groups"] != [order]:
        raise ValueError("unexpected arm order in " + name)
    expected = {f"01-{i}-{arm}.serial" for i,arm in enumerate(order,1)}
    if {d.name for d in folder.glob("*.serial")} != expected:
        raise ValueError("need exactly two serials in " + name)
CHECK
for block in "$root"/evidence/log/negative/sqlite-affinity/block-*; do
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
