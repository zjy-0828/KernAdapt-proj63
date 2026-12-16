"""Reject false positives without changing the original Git files."""
import json
import runpy
from pathlib import Path
import sys

cloud = runpy.run_path(str(Path(__file__).with_name("replay_cloud.py")))
batch = cloud["batch"]


def rejected(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise SystemExit("unexpected cloud evidence acceptance")


def main(ref):
    files = batch(ref, "ww14-uncontended", 26, "OUTER-SHA256SUMS")
    for path, key, value in (("M0/receipt.json", "contention_cases", 1),
                             ("M1/admitted-build.json", "make_rc", 1)):
        obj = json.loads(files[path])
        obj[key] = value
        rejected(cloud["ww"], {**files, path: json.dumps(obj).encode()})
    rejected(cloud["ww"], {**files, "M1/config.txt": files["M0/config.txt"]})
    # Keep the receipt's raw hash in sync to exercise the inner counter check.
    raw = files["M0/serial.raw"].replace(b"completed=1000", b"completed=999", 1)
    receipt = json.loads(files["M0/receipt.json"])
    receipt["raw"]["serial.raw"]["sha256"] = cloud["sha"](raw)
    rejected(cloud["ww"], {**files, "M0/serial.raw": raw, "M0/receipt.json": json.dumps(receipt)})
    serial = batch(ref, "reader08-ordinary", 31)["candidate/reader.serial"].decode()
    for old, new in (("eff=19 released=0", "eff=120 released=0"),
                     ("restored=3", "restored=2"), ("exclusive=1", "exclusive=0")):
        rejected(cloud["reader"], serial.replace(old, new, 1))
    print("7 cloud misclassification, config, counter and reader mutations rejected")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
