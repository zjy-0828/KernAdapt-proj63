#!/usr/bin/env bash
# Recompute the two application studies from raw records. Preserve the results.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
e="$root/evidence/proj63/2026-12-08-applications"
out=$(mktemp -d)
printf '重放目录 %s\n' "$out"
(cd "$e" && sha256sum -c SHA256SUMS)
mkdir "$out/restore" "$out/http"
tar -xf "$e/source-restore.tar.gz" -C "$out/restore"
tar -xf "$e/http-runs.tar.gz" -C "$out/http"
for batch in pilot observed holdout; do
    python3 "$root/tests/proj63/source-restore/analyze.py" "$out/restore/$batch" "$out/restore/check-$batch"
done
diff -ru "$out/restore/decision" "$out/restore/check-holdout"
diff -ru "$out/restore/pilot-audit" "$out/restore/check-pilot"
for batch in pilot readiness service-pilot service-clean filter-diag filter-pilot; do
    python3 "$root/tests/proj63/http-epoll/replay.py" "$out/http/$batch" > "$out/http/check-$batch.json"
    cmp "$out/http/$batch.replayed.json" "$out/http/check-$batch.json"
done
mkdir "$out/clean"
tar -xf "$e/clean-reproduction.tar.gz" -C "$out/clean"
python3 "$root/tests/proj63/http-epoll/replay.py" "$out/clean/verification-boots" > "$out/clean/checked.json"
cmp "$out/clean/live-verify.json" "$out/clean/checked.json"
printf '独立干净副本两次启动已复算。\n'
printf '源码恢复 44 次和 HTTP 12 次启动记录已逐项复算，含原判据拒绝的批次。\n'

# Rebuild the final filter-pilot initramfs byte-for-byte from the local package.
# gen_init_cpio is the archived x86_64 Linux tool from the measured build.
if [[ "$(uname -sm)" == "Linux x86_64" ]]; then
    inputs="$out/frozen"
    mkdir "$inputs"
    tar -xf "$e/frozen-inputs.tar.xz" -C "$inputs"
    (cd "$inputs" && sha256sum -c "$e/live-files.sha256")
    gzip -dc "$root/evidence/proj63/2026-12-07-phase4-sql/root.cpio.gz" > "$out/base.cpio"
    python3 - "$root" "$inputs" "$out" <<'PYTHON'
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

root, frozen, out = map(Path, sys.argv[1:])
code = root / "tests/proj63/http-epoll"
sources = {"/init": code / "init", "/http.conf": code / "nginx.conf",
           "/nginx": frozen / "inputs/pkg/usr/sbin/nginx", "/client": frozen / "inputs/client",
           "/bin/scx_candidate": frozen / "filter-elf"}
sources.update({"/http-libs/" + p.name: p for p in sorted((frozen / "inputs/libs").iterdir())})
spec = out / "list"
spec.write_text("dir /http-libs 0755 0 0\n" + "".join(
    f"file {key} {path} 0755 0 0\n" for key, path in sources.items()))
rebuilt = out / "filter.cpio"
with (out / "base.cpio").open("rb") as base, rebuilt.open("xb") as target:
    shutil.copyfileobj(base, target)
    subprocess.run([str(frozen / "db/build-native/usr/gen_init_cpio"), "-t", "0", str(spec)],
                   check=True, stdout=target)
expected = json.loads((out / "http/filter-pilot/plan.json").read_text())["cpio"]
if hashlib.sha256(rebuilt.read_bytes()).hexdigest() != expected:
    sys.exit("HTTP initramfs SHA-256 mismatch")
print("HTTP initramfs SHA-256", expected)
PYTHON
fi
