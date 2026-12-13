"""Revalidate raw serial, launch, receipts and hashes against a trusted build manifest."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from audit_typed_reader import audit, verify_identity
from outer import append, verify_outer

KIT = Path(__file__).resolve().parents[2] / "kernel/locking/rwlock"
MANIFEST = KIT / "validated-build.json"

def sha(data):
    return hashlib.sha256(data).hexdigest()

def read_json(path):
    def unique(pairs):
        value = {}
        for key, field in pairs:
            if key in value:
                raise ValueError(f"duplicate field {key} in {path}")
            value[key] = field
        return value
    return json.loads(path.read_text(), object_pairs_hook=unique)

def verify_receipt(path, arm, manifest, identities, fixture=None):
    rec = read_json(path/"result.json")
    raw = (path/"guest.serial").read_bytes()
    ident = rec["id"]
    if not re.fullmatch(r"reader-[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}", ident) or ident in identities:
        raise ValueError(f"invalid or duplicate run UUID in {path}")
    identities.add(ident)
    kind = "legacy" if fixture else "reader"
    config_digest = sha((KIT / (arm+".config")).read_bytes())
    trusted = manifest["profiles"][arm]
    if (rec["passed"] is not True or type(rec["qemu_rc"]) is not int or rec["qemu_rc"] != 0
        or rec["arm"] != arm or rec["config_sha256"] != config_digest
        or trusted["config_sha256"] != config_digest or rec["kernel_sha256"] != trusted["kernel_sha256"]
        or rec["initrd_sha256"] != manifest[kind+"_initrd_sha256"]):
        raise ValueError(f"receipt or artifact identity mismatch in {path}")
    if fixture:
        from legacy.audit_legacy_regression_v2 import audit as legacy_audit
        from legacy_outer import verify_outer as legacy_outer, append as legacy_append
        inner = legacy_audit(raw, fixture, arm)
        outer = legacy_outer(raw, ident, arm, fixture)
        cmdline = legacy_append(ident, arm, fixture)
    else:
        inner = audit(raw, arm)
        inner["checked_source_sha256"] = verify_identity()
        outer = verify_outer(raw, ident, arm)
        cmdline = append(ident, arm)
    argv = rec["argv"]
    # Compare the entire QEMU option vector. Local tool, BIOS and artifact
    # paths may be relocated. Each of the kernel and initrd options occurs once.
    if argv[:1] == ["taskset"]:
        if argv[1:2] != ["-c"] or not re.fullmatch(r"[0-9,-]+",argv[2]):
            raise ValueError(f"invalid affinity in {path}")
        argv = argv[3:]
    if Path(argv[0]).name != "qemu-system-x86_64":
        raise ValueError(f"unexpected hypervisor in {path}")
    args = argv[1:]
    if args[:1] == ["-L"]:
        if len(args)<4 or args[2] != "-bios":
            raise ValueError(f"invalid QEMU firmware options in {path}")
        args = args[4:]
    fixed = ["-machine","pc","-accel","tcg","-cpu","max","-smp","6,sockets=1,cores=6,threads=1",
             "-m","1536M","-nodefaults","-no-user-config","-nic","none","-display","none",
             "-monitor","none","-serial","stdio","-no-reboot"]
    if (args[:len(fixed)] != fixed or len(args)!=len(fixed)+6
        or args[-6::2] != ["-kernel","-initrd","-append"] or args[-1]!=cmdline
        or Path(args[-5]).name!="bzImage" or not args[-3]):
        raise ValueError(f"launch argument mismatch in {path}")
    # Canonical JSON comparisons distinguish booleans from integers.
    def same(left,right):
        return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)
    if (not same(inner,rec["inner"]) or not same(inner,read_json(path/"inner.stdout"))
        or (path/"inner.stderr").read_bytes() or not same(outer,rec["outer"])
        or inner["fixture_witness_pass"] is not True):
        raise ValueError(f"raw evidence differs from receipt in {path}")
    print(path.name, ident, inner["serial_sha256"])

def replay(root, manifest_path=MANIFEST):
    manifest = read_json(manifest_path)
    if manifest["patch_sha256"] != sha((KIT/"linux-6.18-v5.patch").read_bytes()):
        raise ValueError("kernel patch identity mismatch")
    identities = set()
    for sequence in (1, 2):
        for arm in "ABC":
            verify_receipt(root/f"round-{sequence}-{arm}", arm, manifest, identities)
    return identities

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    args = parser.parse_args()
    replay(args.root, args.manifest)
