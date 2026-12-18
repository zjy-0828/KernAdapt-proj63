# SPDX-License-Identifier: MIT
"""Codex-assisted guest-only lock adapter for the inherited KernAdapt agents.

The selector never accepts a path, an input template or target-arm results.
The transport is supplied by the proj63 harness and may only run a sealed,
fully enumerated cold boot. No host sched_ext, SQL or model service is used.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import math
import os

import critic
import profile_builder
import provenance
import runtime_guard
import scx_executor
import skill_curator
import state_ledger

SKILLS = Path(__file__).resolve().parents[1] / 'skills'
LEGACY = SKILLS / 'scheduler_skill_cards.json'
CARDS = SKILLS / 'proj63_lock_cards.json'
OPS = {'K0': ('default', 'K0'), 'K2': ('scx_lockcoop', 'K2'),
       'K3': ('scx_lockcoop', 'K3'), 'K4': ('scx_lockcoop', 'K4'),
       'C': ('scx_lockcoop', 'K2'), 'L': ('default', 'K0')}
SIGNALS = set("""
requests seconds blocked_hz blocked_fraction lock_wait wait_mean_ns wait_p50_ns wait_p99_ns
wait_precise ordinary_waiters ordinary_blocks pi_up observations rt_fraction ext_fraction
dual_fraction eligible_fraction delayed_fraction passive_fraction fifo_competitors
owner_cpu_ms peer_cpu_ms owner_preempt_score hot_lock_fanin background_jobs background_cpu_ns
background_max_gap_ns available_cpus reserved_cpus allowed_anchor handoff_distance
owner_boost_risk proof grants grant_ns denied helper_jobs helper_cpu_ns
""".split())


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, allow_nan=False, separators=(',', ':'))
    return hashlib.sha256(encoded.encode('utf-8')).hexdigest()


def cards():
    for p in (LEGACY, CARDS):
        require(skill_curator.validate_repository(p)['valid'], 'invalid KernAdapt skills')
    inherited = {s['name']: s for s in skill_curator.load_json(LEGACY)['skills']}
    active = {}
    for card in skill_curator.load_json(CARDS)['skills']:
        op = card['action']['tunables']['guest_profile']
        require(op in OPS and op not in active and card['action']['scheduler'] == OPS[op][0]
                and card['status'] in ('candidate', 'validated')
                and set(card['applicability']['required_signals']) <= SIGNALS, 'skill mismatch')
        parent = inherited[card['extends']]
        require(parent['status'] in ('candidate', 'validated'), 'disabled parent')
        active[op] = card
    require(active.keys() == OPS.keys(), 'incomplete action space')
    return active


def calibrate(pilots):
    """Select supported hypotheses from earlier comparable boots, without labels."""
    bins = {}
    for r in pilots.values():
        cfg = dict(r['params'])
        # Class and assist are treatment attributes, never matching inputs.
        cfg.pop('class')
        cfg['flag'] &= ~16
        key = fingerprint([r['meta']['kernel'], r['meta']['bpf'], r['meta']['initrd'], cfg])
        arm = 'L' if r['metrics'].get('service') else r['meta']['mode']
        group = bins.setdefault(key, {})
        require(arm not in group, 'pilot collision')
        group[arm] = r
    basis = {op: [] for op in OPS if op != 'K0'}
    for key, batch in sorted(bins.items()):
        control = batch['K1']
        m = control['metrics']
        reader = 'dual' in m
        require(set(batch) == ({'K0','K1','K2','L'} if reader else {'K0','K1','K2','K3','K4','K5'}),
                'incomplete pilot comparison')
        if 'ordinary_rate' in m:
            # Throughput screens cannot establish a benefit on a fixed latency job.
            continue
        def support(op, base, other, metric, gate):
            left, right = batch[base], batch[other]
            a, b = left['cells']['wait'], right['cells']['wait']
            valid = a['precise'] and b['precise']
            pct = 100*(a['p50']-b['p50'])/a['p50']
            locality = right['metrics'].get('same_pct', 0)-left['metrics'].get('same_pct', 0)
            basis[op].append(dict(left=left['meta']['serial'], right=right['meta']['serial'],
                                  timing_precise=valid, wait_change=pct, same_pp=locality,
                                  received=gate, supported=gate and metric(valid,pct,locality)))
        def faster(valid,pct,pp):
            return valid and pct >= 5
        if reader:
            support('C','K1','K2',faster,batch['K2']['actions']['peer_grants'] > 0)
            support('L','K0','L',faster,batch['L']['metrics']['jobs'] > 0)
        else:
            support('K2','K1','K2',faster,batch['K2']['actions']['write'] > 0 and m['preempted'] > 0)
            support('K3','K1','K3',lambda ok,pct,pp: pp >= 20,
                    batch['K3']['actions']['nest_dsq'] > 0 and not m['M_done'])
            support('K4','K1','K4',lambda ok,pct,pp: faster(ok,pct,pp) and pp >= 20,
                    batch['K4']['actions']['write'] > 0 and batch['K4']['actions']['nest_dsq'] > 0)
    return dict(schema=1, basis=basis,
                support={op:any(s['supported'] for s in v) for op,v in basis.items()})


def build_profile(signals, serial):
    require(set(signals) == SIGNALS, 'unknown or incomplete lock features')
    for k in SIGNALS:
        value = profile_builder.numeric_metric(signals, k)
        require(value is not None and math.isfinite(value) and value >= 0, 'bad feature '+k)
        if k.endswith('_fraction') or k in ('proof','allowed_anchor','handoff_distance',
                                           'owner_preempt_score','owner_boost_risk','wait_precise'):
            require(value <= 1, 'not a fraction '+k)
    require(signals['requests'] > 0 and signals['observations'] > 0 and signals['seconds'] > 0
            and signals['rt_fraction'] + signals['ext_fraction'] <= 1.000000001, 'missing observation')
    return dict(workload={'family':'lock_intensive'}, signals=signals, basis_serial=serial,
                contention=profile_builder.categorical_from_ratio(signals['blocked_fraction'],.8,.25),
                candidate_schedulers=['default','scx_lockcoop'],
                scheduler_skill_cards=list(cards().values()),
                data_provenance=dict(contains_oracle_best=False, scope='completed_observation_window'))


def select(signals, support):
    """Deterministic bounded policy. Inputs are measurements and pilot gates only."""
    s = build_profile(signals,'selection-only')['signals']
    require(set(support) == set(OPS)-{'K0'} and all(type(v) is bool for v in support.values()),
            'unknown pilot basis')
    if s['available_cpus'] != 6 or s['requests'] < 32 or s['blocked_fraction'] < .25:
        return 'K0','insufficient evidence or capacity'
    if s['grants'] or s['helper_jobs'] or s['denied']:
        return 'K0','profile was not passive'
    if s['dual_fraction']:
        if (s['dual_fraction'] < .99 or s['delayed_fraction'] < .65 or
                s['eligible_fraction'] < .95 or not s['wait_precise']):
            return 'K0','no reliable two-reader intervention window'
        if s['fifo_competitors'] == 2 and s['reserved_cpus'] == 1 and support['L']:
            return 'L','two FIFO competitors and a quiescent dedicated service CPU'
        if (not s['fifo_competitors'] and s['passive_fraction'] >= .7 and
                19 <= s['peer_cpu_ms'] <= 23.5 and support['C']):
            return 'C','queued EXT peer crossing the base slice, keep service off'
        return 'K0','no qualified service or peer grant'
    if s['ordinary_waiters'] > 1 and s['background_jobs']:
        return 'K0','multi-client CPU contention risks serializing handoffs'
    if s['proof'] < .5 or s['ext_fraction'] < .5:
        return 'K0','too few validated EXT owners'
    near_slice = (s['ordinary_waiters'] == 1 and s['owner_preempt_score'] >= .7
                  and 19.5 <= s['owner_cpu_ms'] <= 23.5 and s['wait_precise'])
    can_place = (s['allowed_anchor'] >= .75 and s['handoff_distance'] >= .50 and
                 s['ordinary_blocks'] >= 32)
    if near_slice and can_place and support['K4']:
        return 'K4','joint support for holder and switch locality'
    if near_slice and support['K2']:
        return 'K2','remaining holder work near the bounded slice, avoid an occupied anchor'
    if can_place and not s['background_jobs'] and support['K3']:
        return 'K3','eligible cross-vCPU successor without detected anchor pressure'
    return 'K0','no validated low-risk action'


def decision(profile, calibration, strategy='adaptive'):
    s = profile['signals']
    if strategy == 'adaptive':
        op, why = select(s, calibration['support'])
    elif strategy == 'off':
        op, why = 'K0','static baseline'
    elif strategy == 'always':
        op, why = ('L' if s['dual_fraction'] else 'K4'),'static enhanced reference'
    else:
        raise ValueError('unexpected strategy')
    card = cards()[op]
    evidence = ['skill.'+card['name'],'ledger.lock_guest']
    evidence.extend('profile.signals.'+k for k in card['applicability']['required_signals'])
    return dict(scheduler=OPS[op][0], guest_profile=op, strategy=strategy, skill=card['name'],
                rationale=why, evidence_used=evidence, risks=card['known_failures'],
                confidence=1.0 if strategy!='adaptive' else .5,  # schema field, not a fitted probability
                expected_benefit=card['expected_effect'], validation_plan=card['validation_plan'],
                rollback_conditions=card['rollback_conditions'], basis=fingerprint(calibration))


def manifest(ledger, profile, chosen, job, protocol):
    return dict(target='diskless-kvm', protocol=protocol, scheduler=chosen['scheduler'],
                guest_profile=chosen['guest_profile'], job=job,
                profile=fingerprint(profile), decision=fingerprint(chosen),
                ledger=fingerprint(ledger))


def check_job(job, op, signals, allow_rejection):
    """A policy can enable an existing action, never change the workload."""
    if job['test']=='reject':
        return (allow_rejection and op=='K4' and job==dict(mode='K4',test='reject',flavor='diag',
                                                            params=[],timeout=120))
    if (set(job) != {'mode','test','flavor','params','timeout'} or job['flavor'] != 'measure'
            or job['mode'] != OPS[op][1] or not 1 <= job['timeout'] <= 180):
        return False
    cfg={}
    for arg in job['params']:
        k,v=arg.split('=')
        if not k.startswith('ka.') or k[3:] in cfg or not v.isdecimal():
            return False
        cfg[k[3:]]=int(v)
    if (not set(cfg)<=set('kind n warm mask hot pause work bg grant trace trylock flag window'.split())
        or cfg.get('trace')!=0 or cfg.get('grant',1800) not in (1800,3500)
        or cfg.get('mask',6) not in (6,12,22) or not 0 < cfg['work'] <= 30000000):
        return False
    flag=cfg.get('flag',0)
    reader=job['test']=='reader'
    if (op in ('L','C') and not reader) or bool(signals['dual_fraction']) != reader:
        return False
    if job['test']=='stream':
        return (cfg['kind']==7 and flag==32768 and cfg['window']==30
                and not cfg.get('warm') and not cfg.get('trylock'))
    if not (0<cfg['n']<=1024 and 0<=cfg['warm']<=256):
        return False
    if reader:
        return (op in ('L','C','K0') and cfg['kind'] in (8,9)
                and flag in (0,1,16,17) and bool(flag&16)==(op=='L')
                and (op!='L' or (signals['reserved_cpus']==1 and signals['dual_fraction']==1)))
    return (job['test']=='mutex' and cfg['kind'] in (1,3,4,5) and not flag
            and cfg.get('trylock',0) in (0,1))


def preflight(ledger, profile, chosen, instance, *, training, expected_job,
              protocol, authenticated, idle, allow_rejection=False):
    ctx=runtime_guard.build_policy_context(
        phase='preflight',decision=chosen,ledger=ledger,profile=profile,manifest=instance,
        dry_run=False,requires_executor=True,intent='online',
        environment_compatible=authenticated)
    result=runtime_guard.evaluate_policy_context(ctx)
    block=result['blocking_reasons']
    try:
        l=ledger['lock_guest']
        op=chosen['guest_profile']
        s=profile['signals']
        if (not authenticated or not idle or l['collection_status']!='ok' or not l['disabled_after_profile']
            or l['kvm_cpus']!=6 or len(set(l['pin']))!=6 or len(l['qa'])!=64
            or ledger['benchmark']['protocol']!='proj63-6.18-fresh-diskless-kvm'
            or chosen['scheduler'] not in ledger['sched_ext']['allowed_schedulers']):
            block.append('unverified_lock_guest_or_active_instance')
        if profile != build_profile(s,l['serial_sha256']):
            block.append('modified_or_leaking_profile')
        if chosen != decision(profile,training,chosen['strategy']):
            block.append('decision_drift')
        if instance != manifest(ledger,profile,chosen,expected_job,protocol):
            block.append('manifest_drift')
        if not check_job(instance['job'],op,s,allow_rejection):
            block.append('guest_scope')
    except (AttributeError,KeyError,IndexError,ValueError,TypeError):
        block.append('malformed_lock_batch')
    result.update(verdict='block' if block else 'allow', manifest=instance)
    return result


def postflight(status, log_exists, *, integrity, clean):
    ctx=runtime_guard.build_policy_context(phase='postflight',status=status,benchmark_log_expected=True,
                                            benchmark_log_exists=log_exists,dry_run=False)
    result=runtime_guard.evaluate_policy_context(ctx)
    if not integrity or not clean or status['returncode']:
        result['blocking_reasons'].append('guest_rejected_or_incomplete')
    if result['blocking_reasons']:
        result['verdict']='block'
    return result


def review(directory):
    """Use the inherited Critic; timestamps live in the append-only run journal."""
    d=Path(directory)
    files={name:d/(name+'.json') for name in ('ledger','profile','decision','status','preflight','postflight')}
    args=argparse.Namespace(**files,run_id=d.name,benchmark_log=d/'boot/serial.log')
    report,trajectory,failure=critic.build_reports(args,lock_batch=True)
    report.pop('timestamp')
    return dict(report=report,trajectory=trajectory,failure=failure)


def graph(directory,assessment):
    """Use the native dependency graph, with relocatable file references."""
    d=Path(directory)
    files={name:d/(name+'.json') for name in
           ('ledger','profile','decision','status','manifest','preflight','postflight')}
    doc={k:scx_executor.read_json(v) for k,v in files.items()}
    sources={k:str(v) for k,v in files.items()}
    sources.update(default_metrics=None,benchmark_log=str(d/'boot/serial.log'),
                   guard_preflight=sources['preflight'],guard_postflight=sources['postflight'])
    doc['guard_preflight']=doc.pop('preflight')
    doc['guard_postflight']=doc.pop('postflight')
    failures=dict(assessment['failure'])
    if assessment.get('regression'):
        failures={**failures,'categories':failures['categories']+['scheduler_regression']}
    g=provenance.build_dependency_graph(**doc,default_metrics=None,agent_run=None,failure=failures,
        artifact_store=None,memory_store=None,skill_curation={'skill':doc['decision']['skill']},
        human_gate=None,durable_summary=None,typed_event_bus=None,sources=sources)
    # The inherited graph uses action.load_scx for all attempts. Make the
    # requested guest action and its verified result explicit, including K0.
    for node in g['nodes']:
        if node['id']=='action.load_scx':
            node.update(guest_profile=doc['decision']['guest_profile'],
                        attempted=doc['decision']['scheduler']!='default',
                        attached=doc['status']['attached'])
    def portable(x):
        if isinstance(x,dict):
            return {k:portable(v) for k,v in x.items()}
        if isinstance(x,list):
            return [portable(v) for v in x]
        if isinstance(x,str) and x.startswith(str(d) + os.sep):
            return Path(x).relative_to(d).as_posix()
        return x
    return portable(g)
