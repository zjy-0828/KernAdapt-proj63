"""Project the verified second reservation experiment onto its two matched arms.

SPDX-License-Identifier: MIT. Codex-assisted offline reporting utility.
"""
import csv
import hashlib
import re
import sys
from pathlib import Path
from zipfile import ZipFile

PIN = "66b12e437888335a6b7b33b8a9536f31974e96fcf31602f30bd363aaaa497b5a"


def windows(source):
    if hashlib.sha256(source.read_bytes()).hexdigest() != PIN:
        raise ValueError("expected the original Q archive, not the earlier 2 ms pilot")
    with ZipFile(source) as archive:
        for block in range(1, 13):
            for tag, label in (("R", "R"), ("P", "Q")):
                raw = archive.read(f"final-q/boots/{block:02}-{tag}/serial.log")
                serial = hashlib.sha256(raw).hexdigest()
                data = re.findall(rb"KA_PRESSURE ROW ([^\r\n]+)", raw)
                for window in range(0 if block <= 8 else 4, 12):
                    roles = [list(map(int, line.split())) for line in data
                             if int(line.split()[0]) == window]
                    slow = roles[-1]
                    yield (block, window, label, slow[6] + slow[7], slow[8],
                           slow[14] - slow[13], roles[-3][16], serial)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 -IB scripts/export_q_windows.py Q_ARCHIVE.zip")
    sys.stdout.reconfigure(encoding="utf-8", newline="")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("block", "window", "arm", "w2_service", "w2_pending",
                     "w2_peak_ns", "w0_p99_ns", "serial_sha256"))
    writer.writerows(windows(Path(sys.argv[1])))
