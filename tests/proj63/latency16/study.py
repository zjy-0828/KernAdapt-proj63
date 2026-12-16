"""Pre-register the Linux 6.18 KVM comparison matrices and analyze every pair."""
import argparse
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
from candidate import LAB
from series import sha, order
from verify_images import verify

HERE = Path(__file__).resolve().parent
# Compare ordinary usage against an explicit opt-in task in separate arms.
LOCKS = '01,02,03,04,05,08,09,10,11,12,13,14,16,17'.split(',')
CASES = {
    'main': ('NOPC', '0xfffffff', 320000, 1600000, 4000000),
    'v5': ('NBPL', '0xf1ff200', 320000, 1600000, 4000000),
    'short': ('NPCL', '0xfffffff', 32000, 320000, 1500000),
}
PI = dict(N='00000', O='00000', B='11110', P='11111', C='11111', L='11111')


def check(ok, message):
    if not ok:
        raise ValueError(message)


def validate(plan, images, arms):
    check(''.join(images) == arms and len(set(plan['sha256'].values())) == len(arms), 'arms')
    for key, img in images.items():
        check(img['arm'] == ('C' if key == 'L' else key), key + ' build')
        check(img['fixture']['options'] == dict(SERVICE=3 if key == 'L' else 0,
            CLOCK_LOCAL=1, EVENTS=0, LOCAL_CASE=0), key + ' fixture')
        if key in 'CL':
            spec = img['candidate']
            check(spec['us'] == 32 and [p[:2] for p in spec['patches']] == LOCKS, key + ' patches')
    if 'C' in images and 'L' in images:
        check(images['C']['candidate'] == images['L']['candidate'], 'L must have identical core')


def invoke(*args, target=None):
    cmd = [sys.executable, '-B', HERE/args[0], *args[1:]]
    if target:
        with target.open('w') as f:
            subprocess.run(cmd, check=True, stdout=f)
    else:
        subprocess.run(cmd, check=True)


def run(study, action, prefix):
    arms, mask, small, large, med = CASES[study]
    pre = action.endswith('check')
    blocks = 2 if pre else 12
    pairs = [''.join(v) for v in combinations(arms, 2)]
    params = (f'p63.n=1024 p63.u=10000 p63.warm=256 p63.mask={mask} '
              f'p63.short={small} p63.long={large} p63.med={med}')
    base = prefix + study
    out = LAB / (base + ('-check' if pre else '12'))
    stats = LAB / (out.name + '-stats')
    screen = LAB / (base + '-check-stats')
    paths = {k: LAB/'images'/('apicservice/C' if k == 'L' else 'apic1/'+k)/'bzImage' for k in arms}
    if not action.startswith('analyze'):
        if not pre:
            check((screen/'gaps.csv').is_file(), 'complete screen first')
        spec = dict(images={k:str(p) for k,p in paths.items()},
                    sha256={k:sha(p) for k,p in paths.items()})
        validate(spec, verify(spec), arms)
        invoke('series.py', out, params, *(f'{k}={v}' for k,v in paths.items()),
               '--blocks', str(blocks), '--timeout', '520')
    plan = json.loads((out/'plan.json').read_text())
    check(plan['order'] == order(arms, blocks) and plan['params'] == params, 'plan')
    images = verify(plan)
    validate(plan, images, arms)
    stats.mkdir(exist_ok=True)
    (stats/'images.json').write_text(json.dumps(images, indent=2)+'\n')
    invoke('stats.py', out, stats, '--pairs', *pairs)
    invoke('replay.py', out, stats)
    audit = json.loads((stats/'audit.json').read_text())
    for boot in audit['boots']:
        key = Path(boot['path']).name[-1]
        cfg = boot['config']
        check(cfg['pi'] == PI[key] and cfg['service_cpu'] == (2 if key == 'L' else None),
              'unexpected executed configuration ' + boot['path'])
    if not pre:
        target = stats/'qualification.json'
        invoke('qualify.py', out, stats, screen/'gaps.csv', '--pairs', *pairs, target=target)
        q = json.loads(target.read_text())
        print('Complete all-pairs comparisons passing both timing gates',
              sum(r['formal_ready'] for r in q['comparisons']), '/', len(q['comparisons']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('study', choices=CASES)
    parser.add_argument('action', choices=('check', 'run', 'analyze-check', 'analyze-run'))
    parser.add_argument('--prefix', default='', help='fresh directory prefix on reproduction')
    args = parser.parse_args()
    check(not args.prefix or args.prefix.replace('-', '').isalnum(), 'prefix')
    run(args.study, args.action, args.prefix)
