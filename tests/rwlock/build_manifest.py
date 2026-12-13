"""Capture identities from compiled images, .configs and initramfs before booting."""
import argparse
import json
from pathlib import Path
from replay import KIT, sha

p = argparse.ArgumentParser()
p.add_argument("build", type=Path)
p.add_argument("reader_initrd", type=Path)
p.add_argument("--legacy-initrd", type=Path)
args = p.parse_args()
m = {"profiles": {}, "reader_initrd_sha256": sha(args.reader_initrd.read_bytes()),
     "patch_sha256": sha((KIT/"linux-6.18-v5.patch").read_bytes())}
for arm in "ABC":
    out = args.build / ("build-"+arm)
    config = (out/".config").read_bytes()
    if config != (KIT/(arm+".config")).read_bytes():
        raise ValueError(f"unqualified config {out}")
    m["profiles"][arm] = {"kernel_sha256": sha((out/"arch/x86/boot/bzImage").read_bytes()),
                          "config_sha256": sha(config)}
if args.legacy_initrd:
    m["legacy_initrd_sha256"] = sha(args.legacy_initrd.read_bytes())
print(json.dumps(m, indent=2))
