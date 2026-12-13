"""Replace both C receipt image digests together. The trusted build must reject them."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
from replay import replay

root = Path(sys.argv[1])
with tempfile.TemporaryDirectory() as td:
    out = Path(td)
    for sequence in (1,2):
        for arm in "ABC":
            name = f"round-{sequence}-{arm}"
            shutil.copytree(root/name, out/name)
        path = out/f"round-{sequence}-C/result.json"
        record = json.loads(path.read_text())
        record["kernel_sha256"] = "0"*64
        path.write_text(json.dumps(record))
    try:
        replay(out)
    except ValueError as error:
        if "artifact identity mismatch" not in str(error):
            raise
        print("PASS: both C receipts replaced with the same wrong image digest, replay rejected")
    else:
        raise RuntimeError("modified C receipts were accepted")
