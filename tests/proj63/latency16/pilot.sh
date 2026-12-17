#!/bin/bash
# Check the actual fixed kernel inputs before spending any guest time.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
PYTHONPATH="$t" python3 -B - "${@:3}" <<'PY'
import sys
from pathlib import Path
from verify_images import verify
from series import sha
args = sys.argv[1:]
keys = args[:args.index('--blocks')]
images = dict(line.split('=',1) for line in keys)
if len(images) != len(keys) or len(images) not in (2,3,4):
    raise ValueError('unexpected pilot inputs')
info = verify(dict(images=images, sha256={k:sha(Path(p)) for k,p in images.items()}))
print('Pilot images verified', ' '.join(k+'='+v['image_sha256'][:12] for k,v in info.items()))
PY
exec python3 -B "$t/series.py" "$@"
