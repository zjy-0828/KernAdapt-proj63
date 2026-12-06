"""Fetch the pinned Ubuntu archives to a new lab without installing host services."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from urllib.request import urlopen
manifest, dest = map(Path,sys.argv[1:])
dest.mkdir(exist_ok=False,parents=True)
for row in json.loads(manifest.read_text()):
    target=dest/row["file"]
    with urlopen(row["url"],timeout=120) as source:
        data=source.read()
    if sha256(data).hexdigest()!=row["sha256"]:
        raise ValueError("Package checksum mismatch: "+row["package"])
    target.write_bytes(data)
    print(row["package"], row["version"])
