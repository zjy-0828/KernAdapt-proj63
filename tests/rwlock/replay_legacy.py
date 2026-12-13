"""Verify both legacy control fixtures and unique UUIDs across all twelve boots."""
import argparse
from pathlib import Path
from legacy.audit_legacy_regression_v2 import verify_inputs
from replay import MANIFEST, read_json, replay, verify_receipt

p = argparse.ArgumentParser()
p.add_argument("root", type=Path)
p.add_argument("--manifest", type=Path, default=MANIFEST)
args = p.parse_args()
verify_inputs()
identities = replay(args.root, args.manifest)
manifest = read_json(args.manifest)
for fixture in ("typed-action", "rwsem-fifo"):
    for arm in "ABC":
        verify_receipt(args.root/f"legacy-{fixture}-{arm}", arm, manifest, identities, fixture)
