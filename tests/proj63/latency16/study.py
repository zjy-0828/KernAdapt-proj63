"""Pre-register the Linux 6.18 KVM comparison matrices and analyze every pair."""
import argparse
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
from candidate import LAB, PATCH, SELECTED
from series import sha, order
from verify_images import verify

HERE = Path(__file__).resolve().parent
# Compare ordinary usage against an explicit opt-in task in separate arms.
LOCKS = '01,02,03,04,05,08,09,10,11,12,13,14,16,17'.split(',')
CASES = {
    'main': ('NOPC', '0xfffffff', 320000, 1600000, 4000000),
    'v5': ('NBPL', '0xf1ff200', 320000, 1600000, 4000000),
    'short': ('NPCL', '0xfffffff', 32000, 320000, 1500000),
    'final': ('NPFL', '0xfffffff', 320000, 1600000, 4000000),
    'brief': ('NPFL', '0xfffffff', 32000, 320000, 1500000),
    # Failed 10-N clock bound in the original stress matrix. These are the
    # four affected primary rows and the service's double-interference case.
    'accept': ('NPFL','0x124240',1600000,4800000,12000000),
    'stress': ('NPFL', '0xf1e5e4e', 1600000, 4800000, 12000000),
    'chainassist': ('NPQT', '0x121200', 1600000, 3200000, 8000000),
    'idleassist': ('NPLQ', '0x121200', 1600000, 3200000, 8000000),
    'mutexowner': ('NPFC', '0xc', 32000, 1600000, 4000000),
    'agedplain': ('NPFA', '0x40400', 3200000, 4800000, 10000000),
    'aged': ('NPFA', '0x40400', 3200000, 4800000, 10000000),
    'backend': ('NBPL', '0xf1ff200', 320000, 1600000, 4000000),
    'extra': ('NPCF', '0xf004040c', 320000, 1600000, 4000000),
}
# Confirm a single selected patch stack with and without its explicitly
# provisioned service. v2multi uses the extra-medium fixture in all arms.
V2 = {
    'v2main':  ('NPCL', '0xfffffff',  320000, 1600000, 4000000),
    'v2brief': ('NPCL', '0xfffffff',   32000,  320000, 1500000),
    'v2long':  ('NPCL', '0xc1a5a4e', 3200000, 4800000, 12000000),
    'v2multi': ('NPFC', '0xf004040c', 320000, 1600000, 4000000),
}
# Keep the same C lock binary sources for the optional priority policy.
V2_AGED = ('v2aged','v2plain')
V2.update({name:('NPCA','0x40400',3200000,4800000,10000000) for name in V2_AGED})
CASES.update(V2)
XM = {'extra','aged','v2aged','v2multi','mutexowner'}
# Reader comparisons keep the same role placement and fixed work budgets.
# G runs unassisted. L and T are prior service controls for specific variants.
DUAL_TRIALS = {
    'readerexit': ('NPJD', 'retire-join/C', ['48','39','45','55','40','56']),
    'readerorder': ('NPFG', 'order-curr/C', ['48']),
    'readerjoin': ('NPTJ', 'select-join/C', ['48','39','45','55','40']),
    'readersplit': ('NPTK', 'eager-join/C', ['48','39','45','52','40']),
    'readerlate':  ('NPLY', 'running-peer/C', ['39','45','46','51']),
    'readerselect': ('NPLC', 'select-peer/C', ['48','39','45','55']),
    'readereager': ('NPLZ', 'eager-peer/C', ['39','45','52']),
}
for study, (arms, _, _) in DUAL_TRIALS.items():
    CASES[study] = (arms, '0xf121200', 1600000, 3200000, 8000000)
# Match the piloted dual-interference loads and both single-sided spin controls.
CASES['readerexit'] = ('NPJD','0xc121200',1600000,4800000,12000000)
JOIN_BUDGETS = {
    'joinrepeat': ('NDQY','0x101000',320000,1600000,4000000),
    'joinpoll': ('NDQY','0x101000',1600000,4800000,12000000),
}
CASES.update(JOIN_BUDGETS)
POLL_STUDIES = {'accept', 'joinpoll', 'stress', 'v2long', *V2_AGED, 'aged', 'agedplain', 'idleassist', 'chainassist', *DUAL_TRIALS}
PI = dict(N='00000', O='00000', B='11110', P='11111', C='11111', L='11111', F='11111', Q='11111', T='11111', A='11111',G='11111',Y='11111',Z='11111',J='11111',K='11111',D='11111')


def check(ok, message):
    if not ok:
        raise ValueError(message)


def selection():
    # This manifest names a single frozen core for both opt-in and ordinary
    # use. Switching a core between precheck and run fails qualification.
    spec=json.loads((HERE/'selection.json').read_text())
    check(tuple(spec['patches']) == SELECTED, 'patch order differs from kernel series')
    return spec


def v2():
    # Always check both the published series and the effective build.
    spec=json.loads((HERE/'v2.json').read_text())
    files=(PATCH/'series-v2').read_text().splitlines()
    check(files == [next(PATCH.glob(k+'-*.patch')).name for k in spec['patches']],
          'v2 patch order')
    check(spec['patches'][:len(SELECTED)] == list(SELECTED), 'v2 frozen prefix')
    return spec


def image_paths(arms, study):
    groups = {k:'apic1/'+k for k in 'NOPBC'}
    groups['L']='apicservice/C'
    if study in V2:
        profile=v2()
        family='xm5' if study in XM else 'aligned5'
        groups=dict(N=family+'/N', P=family+'/P', F=family+'/C',
                    C=profile['extra' if study in XM else 'ordinary']+'/C',
                    L=profile['service']+'/C')
        if study in V2_AGED:
            groups['A']=profile['aged' if study in XM else 'plain']+'/C'
    elif study in DUAL_TRIALS:
        label,variant,_=DUAL_TRIALS[study]
        check(label==arms,'dual trial labels')
        groups=dict(N='aligned5/N',P='aligned5/P',F='aligned5/C',L='aligned5-service/C',T='chain-assist/C')
        groups[label[-1]]=variant
        if study=='readerexit':
            groups['J']='select-join/C'
    elif study in JOIN_BUDGETS:
        groups=dict(N='aligned5/N', D='retire-join/C', Q='join-iterations/C', Y='join-budget/C')
    elif study=='mutexowner':
        groups=dict(N='xm5/N',P='xm5/P',F='xm5/C',C='late-owner-xm/C')
    elif study=='aged':
        groups=dict(N='xm5/N',P='xm5/P',F='xm5/C',A='aged-xm/C')
    elif study=='agedplain':
        groups=dict(N='aligned5/N',P='aligned5/P',F='aligned5/C',A='aged-normal/C')
    elif study=='chainassist':
        groups=dict(N='aligned5/N', P='aligned5/P', Q='idle-assist/C', T='chain-assist/C')
    elif study=='idleassist':
        label='aligned5'
        groups=dict(N='aligned5/N', P='aligned5/P', L=label+'-service/C', Q='idle-assist/C')
    elif study=='backend':
        label=selection()['profile']
        groups=dict(N='separate/N',B='separate/B',P='separate/P',L=label+'-service/C')
    elif study=='extra':
        groups=dict(N='xm1/N',P='xm1/P',C='xm1/C',F='xm1-final/C')
    elif 'F' in arms:
        label=selection()['profile']
        groups=dict(N='separate/N',P='separate/P',F=label+'/C',L=label+'-service/C')
    return {k:LAB/'images'/groups[k]/'bzImage' for k in arms}


def validate(plan, images, arms, study):
    check(''.join(images) == arms and len(set(plan['sha256'].values())) == len(arms), 'arms')
    for key, img in images.items():
        check(img['arm'] == ('C' if key in 'FLAQTGYZJKD' else key), key + ' build')
        opts=dict(SERVICE=3 if (key in 'LQTYZJKD' or (key=='C' and study=='readerselect')) else 0,CLOCK_LOCAL=1,EVENTS=0,LOCAL_CASE=0)
        if study in V2 or study in JOIN_BUDGETS:
            check('~22.04.5)' in img['toolchain'], key+' toolchain')
        if 'F' in arms or study in ('backend','idleassist','chainassist') or study in DUAL_TRIALS or study in V2 or study in JOIN_BUDGETS:
            opts['SEPARATE_LINES']=1
        if study in XM:
            opts['EXTRA_MEDIUM']=1
        if key=='A':
            opts['AGED_ONCE']=1
        check(img['fixture']['options'] == opts, key + ' fixture')
        if key in 'CFLAQTGYZJKD':
            spec = img['candidate']
            keys = selection()['patches'] if (key in 'FL' and ('F' in arms or study in ('backend','idleassist','chainassist'))) else LOCKS
            if study in V2 and key in 'CL':
                keys=v2()['patches']
            if study in DUAL_TRIALS:
                label,_,suffix=DUAL_TRIALS[study]
                keys=selection()['patches'] + (suffix if key==label[-1] else [])
            if study=='readerexit' and key=='J':
                keys=selection()['patches']+DUAL_TRIALS['readerjoin'][2]
            if study=='mutexowner' and key=='C':
                keys=selection()['patches']+['58']
            if key=='A':
                keys=v2()['patches'] if study in V2_AGED else selection()['patches'] + ['37','38']
            if key=='Q':
                keys=selection()['patches'] + ['39']
            if key=='T':
                keys=selection()['patches'] + ['39','40']
            if study in JOIN_BUDGETS:
                keys=selection()['patches']+DUAL_TRIALS['readerexit'][2]+{'D':[],'Q':['63'],'Y':['63','64']}[key]
            check(spec['us'] == 32 and [p[:2] for p in spec['patches']] == keys,
                  key + ' patches')
    if study in V2_AGED:
        check('38' in v2()['patches'] and images['C']['candidate']==images['A']['candidate'],
              'once requires an identical, supported core')
    if 'L' in images and ('C' in images or 'F' in images) and study not in DUAL_TRIALS:
        baseline='F' if 'F' in arms else 'C'
        check(images[baseline]['candidate'] == images['L']['candidate'],
              'L must have identical core')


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
    if study in POLL_STUDIES:
        params = 'idle=poll '+params
    base = prefix + study
    out = LAB / (base + ('-check' if pre else '12'))
    stats = LAB / (out.name + '-stats')
    screen = LAB / (base + '-check-stats')
    paths = image_paths(arms, study)
    if not action.startswith('analyze'):
        if not pre:
            check((screen/'gaps.csv').is_file(), 'complete screen first')
        spec = dict(images={k:str(p) for k,p in paths.items()},
                    sha256={k:sha(p) for k,p in paths.items()})
        validate(spec, verify(spec), arms, study)
        invoke('series.py', out, params, *(f'{k}={v}' for k,v in paths.items()),
               '--blocks', str(blocks), '--timeout', '780' if study in ('stress','v2long') else '520')
    plan = json.loads((out/'plan.json').read_text())
    check(plan['order'] == order(arms, blocks) and plan['params'] == params, 'plan')
    images = verify(plan)
    validate(plan, images, arms, study)
    stats.mkdir(exist_ok=True)
    (stats/'images.json').write_text(json.dumps(images, indent=2)+'\n')
    invoke('stats.py', out, stats, '--pairs', *pairs)
    invoke('replay.py', out, stats)
    audit = json.loads((stats/'audit.json').read_text())
    for boot in audit['boots']:
        key = Path(boot['path']).name[-1]
        cfg = boot['config']
        log = (Path(boot['path'])/'serial.log').read_text()
        check(('using polling idle threads' in log)==(study in POLL_STUDIES), 'guest idle mode')
        check(bool(cfg.get('extra_medium')) == (study in XM), 'extra workload')
        check(bool(cfg.get('aged_once')) == (key=='A'), 'one aged deferral opt-in')
        check(cfg['pi'] == PI[key] and cfg['service_cpu'] == (2 if (key in 'LQTYZJKD' or (key=='C' and study=='readerselect')) else None),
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
