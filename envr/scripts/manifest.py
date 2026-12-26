"""Inventory all submitted run evidence. No archive extraction, no result synthesis."""
import hashlib
import sys
from pathlib import Path
root=Path(__file__).resolve().parents[2]
scope=['evidence/log','kernel/locking/rwlock','tests/cooperation','tests/rwlock','kernel/patches/proj63','envr/configs']
for path in sorted(q for name in scope for q in (root/name).rglob('*') if q.is_file()):
    rel=path.relative_to(root)
    if rel.name in ('.gitignore', '.gitattributes') and rel.parent.as_posix()=='evidence/log': continue
    if rel.as_posix()=='evidence/log/SHA256SUMS' or '__pycache__' in rel.parts: continue
    if not path.resolve().is_relative_to(root): sys.exit('external link: '+str(rel))
    print(hashlib.sha256(path.read_bytes()).hexdigest()+'  '+str(rel))
