#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read the V3 ZIP as data only. No extraction or script execution. AI assisted."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import re
import sys
import zipfile

V3 = "2a718cf4b3e87bbc2767c09b861a8c991e73e4faa3c44455a693d370bbcf02da"
NORMALIZED = "d817e76f2bdefdf73e3a3cc98e50c16023229691763c3a5ea0c4f584c1db12a1"


def digest(raw):
    return sha256(raw).hexdigest()


def review(path):
    if digest(path.read_bytes()) != V3:
        raise ValueError("V3 ZIP identity")
    with zipfile.ZipFile(path) as zf:
        def get(n):
            entry, = [q for q in zf.namelist() if Path(q).name == n]
            return zf.read(entry)
        clean = get("linux-6.18-v5-clean.patch")
        gates = get("本轮门禁输出.txt")
        header = gates.decode().split("## make patch-check\n", 1)[1].split("## make recompute")[0]
        names = [PureWindowsPath(x).name for x in
                 re.findall(r"(?m)^(?:PASS|OK)\s+(\S+\.patch)", header)]
        actual = [Path(n).name for n in zf.namelist() if n.endswith(".patch")]
        missing = sorted(set(names)-set(actual))
        if len(actual) != 11 or len(names) != len(set(names)) or len(names) != 12 or \
                missing != ["linux-6.18-v5.patch"] or set(actual)-set(names):
            raise ValueError("archive vs gate coverage")
        warnings = header.split("(28 warning(s))", 1)[1].split("headers consistent", 1)[0]
        counts = Counter(re.findall(r"WARN (R\d+) ", warnings))
        if counts != {"R3": 1, "R4": 23, "R5": 4}:
            raise ValueError("unexpected V3 warnings")
        lf = clean.replace(b"\r\n", b"\n")
        if digest(lf) != NORMALIZED:
            raise ValueError("normalized V5 bytes")
        return dict(zip=V3, gate_log=digest(gates), gate_names=names, in_archive=sorted(actual),
                    absent=missing, v5clean_warnings=counts, v5clean_zip=digest(clean),
                    v5clean_crlf=clean.count(b"\r\n"), v5clean_lf=digest(lf),
                    v5clean_raw_bytes=len(clean), v5clean_lf_bytes=len(lf))


if __name__ == "__main__":
    print(json.dumps(review(Path(sys.argv[1])), indent=2))
