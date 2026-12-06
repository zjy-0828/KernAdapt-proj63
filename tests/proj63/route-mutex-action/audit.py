"""Check the ordinary EXT fixture in one complete serial log; actions are audited separately."""
import argparse
from pathlib import Path
import re


def require(condition, message):
    if not condition:
        raise ValueError(message)


def records(text, label):
    return [
        dict((k, int(v, 16 if k == "lock" else 10))
             for k, v in re.findall(r"(\w+)=([0-9a-f]+)\b", line))
        for line in re.findall(r"\b" + label + r" (trial=[^\r\n]+)", text)
    ]


def verify(path, pi):
    text = path.read_text(errors="replace")
    require(text.count("P63ACTION_DONE trials=4") == 1 and
            text.count("reboot: Power down") == 1, "incomplete guest")
    owners = records(text, "P63ACTION")
    waiters = records(text, "P63WAITER")
    require([r["trial"] for r in owners] == list(range(4)), "owner trial IDs")
    require(len(waiters) == 24, "waiter count")
    require(len({r["lock"] for r in owners}) == 1 and owners[0]["lock"] > 0,
            "one ordinary lock")
    tids = set()
    for r in owners:
        trial = r["trial"]
        group = [w for w in waiters if w["trial"] == trial]
        require([w["slot"] for w in group] == list(range(6)), "six assigned roles")
        role_ids = [r["owner"], *(w["tid"] for w in group)]
        if trial % 2:
            role_ids.append(r["rival"])
        require(min(role_ids) > 0 and len(set(role_ids)) == len(role_ids)
                and not tids.intersection(role_ids), "role TIDs")
        tids.update(role_ids)
        require(r["pi"] == pi and r["waiters"] == 6 and
                (r["class"], r["end_class"], r["prio"], r["end_prio"])
                == (2, 2, 120, 120), "owner class or configuration")
        require(0 < r["held"] < r["work_end"] <= r["released"] and
                r["cpu_ns"] >= 64_000_000, "owner ran across ticks")
        require(r["max_issued"] == 6 and 0 <= r["max_sleep_oncpu"] <= r["max_sleep"] <= 6
                and r["oncpu_samples"] > 0, "controller samples")
        for w in group:
            require(w["class"] == 2 and w["prio"] == 120 and
                    w["cpu"] == 2 + w["slot"] % 2, "waiter class/CPU")
            require(r["held"] <= w["req"] < r["work_end"] <= w["acq"] <= w["rel"],
                    "public acquisitions overlap owner hold")
            if w["first_sleep"]:
                require(w["req"] <= w["first_sleep"] < w["acq"], "sleep snapshot timing")
        sleepers = sum(bool(w["first_sleep"] and w["first_sleep"] < r["work_end"])
                       for w in group)
        require(sleepers > 0 and r["max_sleep_oncpu"] > 0,
                "no sleeping waiter observed while owner held lock and ran")
        if trial % 2:
            require(max(w["req"] for w in group) <= r["rival_start"] <= r["rival_end"],
                    "rival exposure")
        else:
            require(not any(r[k] for k in ("rival", "rival_start", "rival_end",
                                           "rival_batches")), "unexpected rival")
        print(f"trial={trial} pi={pi} cpu_ns={r['cpu_ns']} "
              f"requests=6 slept_during_hold={sleepers} "
              f"max_sleep_oncpu={r['max_sleep_oncpu']} rival_batches={r['rival_batches']}")
    return owners, waiters


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("serial", type=Path)
    p.add_argument("--pi", choices=[0, 1], required=True, type=int)
    args = p.parse_args()
    verify(args.serial, args.pi)
