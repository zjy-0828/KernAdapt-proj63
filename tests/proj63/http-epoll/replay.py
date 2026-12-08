"""Recompute every declared Nginx boot and apply the frozen paired gates."""
import argparse
import json
import statistics
from pathlib import Path

from study import boot_row, need

SECONDARY = ("p99_ns", "p999_ns", "worst_client_ns", "cpu_ticks_per_job", "worker_ticks_per_job")


def evaluate(source):
    plan = json.loads((source / "plan.json").read_text())
    errors, rows, seen = [], [], set()
    for block, order in enumerate(plan["order"], 1):
        for position, arm in enumerate(order, 1):
            tag = f"{block:02}-{position:02}-{arm}"
            folder = source / tag
            try:
                meta = json.loads((folder / "boot.json").read_text())
                need((meta["block"], meta["arm"], meta["id"]) ==
                     (block, arm, source.name + "-" + tag), "boot identity")
                need(meta["uart"] not in seen, "duplicate UART")
                seen.add(meta["uart"])
                rows.append(boot_row(folder, plan))
            except (ValueError, OSError) as error:
                errors.append([tag, str(error)])
    need(rows == json.loads((source / "rows.json").read_text()), "recomputed metrics")
    need(errors == json.loads((source / "failures.json").read_text()), "recomputed rejects")
    votes = {}
    for reference in ("D", "B"):
        pairs = []
        for block in range(1, len(plan["order"]) + 1):
            by_arm = {row["arm"]: row for row in rows if row["block"] == block}
            if reference in by_arm and "E" in by_arm:
                pairs.append({k: by_arm["E"][k] / by_arm[reference][k]
                              for k in ("rps", *SECONDARY)})
        if not pairs:
            continue
        medians = {key: statistics.median(pair[key] for pair in pairs) for key in pairs[0]}
        adequate = sum(pair["rps"] >= 1.05 for pair in pairs)
        qualified = (not errors and len(pairs) == 8 and adequate >= 7 and
                     all(medians[k] <= 1 and sorted(pair[k] for pair in pairs)[6] <= 1.05
                         for k in SECONDARY))
        votes[reference] = dict(n=len(pairs), throughput_threshold_count=adequate,
                                median_ratios=medians, qualified=qualified)
    return dict(valid=len(rows), rejected=errors, comparisons=votes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.source), indent=2))
