"""Replay each boot, retaining the full audit failure independently of the retry result."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests/proj63/route-stage1'))
from audit import digest, inspect, numeric
from interruptible import inspect_chain

for matrix in sorted(Path(sys.argv[1]).glob('formal-*/freeze.json')):
    root = matrix.parent
    assert digest(matrix) == (root/'freeze.sha256').read_text().strip()
    freeze = json.loads(matrix.read_text())
    for item in freeze['plans']:
        boot = root/item['stem']
        arm, mode = item['arm'], item['mode']
        serial = (boot/'serial.txt').read_text()
        raw = [numeric(line) for line in serial.splitlines() if line.startswith('MUTEX_PI ns=')]
        inspect_chain(serial, arm, mode, 'fixed', raw, retry=True)
        try:
            inspect(boot, arm, mode, freeze)
        except ValueError as err:
            result = str(err)
        else:
            result = 'PASS'
        print(f"{boot.parent.name}/{boot.name} retry=PASS full={result}")
