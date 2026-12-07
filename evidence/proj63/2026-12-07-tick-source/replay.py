from pathlib import Path
import json, sys
sys.path.insert(0,'tests/proj63/route-stage1')
from audit import inspect
root=Path(sys.argv[1])
identity=json.loads((root/'matrix/freeze.json').read_text())
for path in sorted((root/'follow').glob('*/boot.json')):
    name=path.parent.name
    try: inspect(path.parent,name.split('-')[1],'trace',identity)
    except ValueError as exc: print(name,'FAIL',exc)
    else: print(name,'PASS')
