"""Require a successful diagnostic replay, including its actual boot artifacts."""
import argparse
import json
from pathlib import Path
from series import sha


def require_checked(path, image):
    boot, = json.loads((path/'checked.json').read_text())['boots']
    if Path(boot['path']).resolve() != path.resolve() or boot['rows_ok'] is not True:
        raise ValueError(f'{path}: failed diagnostic replay')
    for filename in ('rows.bin', 'identity.json', 'serial.log', 'result.json'):
        if sha(path/filename) != boot['sha256'][filename]:
            raise ValueError(f'{path}: diagnostic input differs from replay: {filename}')
    if boot['inputs'][str(image.resolve())] != sha(image):
        raise ValueError(f'{path}: wrong diagnostic image')


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('path', type=Path)
    args.add_argument('--tiers', action='store_true')
    a = args.parse_args()
    image = a.path.parent.parent/'images'/a.path.name/'C/bzImage'
    require_checked(a.path, image)
    if a.tiers:
        require_checked(a.path.with_name(a.path.name+'-tiers'), image)
