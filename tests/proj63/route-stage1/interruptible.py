"""Join original mutex-vm checkpoints with the stage-one LockCoop event stream."""
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mutex-vm'))
from analyze import CASES, CHAIN_CASES, decode, check_case, check_chain


def require(condition, message):
    if not condition:
        raise ValueError(message)


def inspect_chain(text, arm, mode, revision, events, retry=False):
    pi = arm != 'native'
    records, errors = decode(text)
    cases = list(CASES) + list(CHAIN_CASES) + (['chain_retry'] if retry else [])
    require(not errors and len(records['start']) == len(records['complete']) == 1, 'original fixture records')
    require([r['case'] for r in records['begin']] == cases and
            [r['case'] for r in records['end']] == cases, 'expected fixture cases in order')
    require(records['start'][0]['pi_config'] == str(int(pi)) and
            records['start'][0]['chain_protocol'] == '1' and records['start'][0]['cpus'] == '4', 'kernel arm')
    for row in records['end']:
        require(row['violations'] == row['in_lock'] == '0', 'original lock invariant')
    tagged = re.findall(r'P63IC_ADDR single=([0-9a-f]+) chain_a=([0-9a-f]+) chain_b=([0-9a-f]+) ns=(\d+)', text)
    require(len(tagged) == 1, 'one public address map')
    single, lock_a, lock_b = (int(v, 16) for v in tagged[0][:3])
    require(len({single, lock_a, lock_b, 0}) == 4, 'three distinct named locks')
    require(all(row['case'] in cases for row in records['event']), 'unexpected fixture event')
    entries = {}
    for case in cases:
        ss = [r for r in records['event'] if r['case'] == case]
        row = {'mode': 'native'}
        validate = check_chain if case in (*CHAIN_CASES, 'chain_retry') else check_case
        issues = validate(case, ss, pi, row)
        require(not issues, case + ' original oracle ' + str(issues))
        entries[case] = {(r['role'], r['name']): r for r in ss}
    on = 'sched_ext: BPF scheduler "lockcoop" enabled'
    off = 'sched_ext: BPF scheduler "lockcoop" disabled'
    require(text.count(on) == text.count(off) == 1 and
            text.index(on) < text.index('STAGE1_ATTACH ') < text.index('P63IC_ADDR ') <
            text.index('P63 complete') < text.index('STAGE1_AFTER ') < text.index(off) and
            off + ' (unregistered from user space)' in text, 'one uninterrupted scheduler lifetime')
    summary = {'original_cases':len(CASES)+len(CHAIN_CASES), 'retry_cases':int(retry), 'address_A':hex(lock_a), 'address_B':hex(lock_b)}
    if mode != 'trace':
        require(not events, 'trace is off')
        return summary
    timeline=[]
    def edge(case, key, wr, who, request, end, blocked, interruptible):
        t=entries[case]
        target=t[wr,request]['tid']
        holder=next(v['tid'] for (k,n),v in t.items() if k==who)
        start=t[wr,request]['ns']; stop=t[wr,end]['ns']
        local=[e for e in events if e['waiter']==target and e['lock']==key and start<=e['ns']<=stop]
        waits=[e for e in local if e['kind']==1]
        if interruptible and revision=='old':
            require(not waits and not any(e['kind'] in (2,13) for e in local),'baseline missing interruptible edge')
            timeline.append({'case':case,'waiter':target,'lock':hex(key),'owner':holder,'observed':False})
            return
        require(len(waits)==1 and waits[0]['owner']==holder and waits[0]['backend']==key and
                waits[0]['result']==(8 if pi else 32) and waits[0]['ns']<=t[wr,blocked]['ns'],'public wait and actual held backend')
        lower=[e for e in local if e['kind']==4 and e['owner']==holder and e['backend']==key and
               e['ns']>=waits[0]['ns'] and e['result']==(-4 if interruptible else 0)]
        require(lower,'expected real lower return')
        got=[e for e in local if e['kind']==5]
        if interruptible:
            ret=[e for e in local if e['kind']==13]
            require(len(ret)==1 and ret[0]['backend']==key and ret[0]['owner']==holder and
                    ret[0]['result']==-4 and ret[0]['before']==1 and ret[0]['after']==holder and
                    max(e['ns'] for e in lower)<=ret[0]['ns'] and not got,'failed public return and cleaned matching scope')
            if pi:
                h=[e for e in local if e['kind']==2 and e['owner']==holder and e['donor']==target and e['backend']==key and e['ns']<=t[wr,blocked]['ns']]
                require(h,'actual RT donor before blocked witness')
            else:
                require(not any(e['kind']==2 for e in local),'native has no true donation')
        else:
            require(len(got)==1 and got[0]['result']==target and got[0]['backend']==key and got[0]['owner']==holder and
                    max(e['ns'] for e in lower)<=got[0]['ns'],'real owner after ordinary acquisition')
        timeline.append({'case':case,'waiter':target,'owner':holder,'lock':hex(key),'observed':True,'begin_ns':waits[0]['ns'],
                         'return_ns':(ret if interruptible else got)[0]['ns']})
    for role in ('W','H'):
        edge('cancel',single,role,'L','attempt','interrupted','blocked',True)
    for case in CHAIN_CASES:
        cancelled=case=='chain_cancel'
        edge(case,lock_b,'L1','L2','attempt_B','acquired_B','blocked_B',False)
        edge(case,lock_a,'H','L1','attempt_A','interrupted' if cancelled else 'acquired_A','blocked_A',cancelled)
    if retry:
        case = 'chain_retry'
        t = entries[case]
        h = t['H','attempt_A']['tid']
        lo = t['L1','held_A']['tid']
        edge(case,lock_b,'L1','L2','attempt_B','acquired_B','blocked_B',False)
        edge(case,lock_a,'H','L1','attempt_A','interrupted','blocked_A',True)
        start = t['H','retry_attempt_A']['ns']
        finish = t['H','acquired_A']['ns']
        # Both public calls use the same key. Reject stray events even between calls.
        area = [e for e in events if e['waiter']==h and e['lock']==lock_a and
                e['kind'] in (1,4,5,13)]
        waits = sorted((e for e in area if e['kind']==1), key=lambda e:e['ns'])
        returns = sorted((e for e in area if e['kind']==13), key=lambda e:e['ns'])
        ends = sorted((e for e in area if e['kind']==4), key=lambda e:e['ns'])
        require(len(waits)==len(returns)==len(ends)==2 and not any(e['kind']==5 for e in area),
                'exactly two interruptible invocations, no borrowed ordinary GOT')
        require(t['H','signal']['ns'] <= ends[0]['ns'] <= returns[0]['ns'] <= t['H','interrupted']['ns'],
                'first cancellation follows signal')
        require(all(e['site']==0 and e['donor']==0 for e in area),
                'public contention and return event provenance')
        wait, end, ret = waits[1], ends[1], returns[1]
        require(all(e['owner']==lo and e['backend']==lock_a for e in area) and
                returns[0]['ns'] < start <= wait['ns'] <= t['H','retry_blocked_A']['ns'] and
                t['L1','before_A_unlock']['ns'] <= end['ns'] <= ret['ns'] <= finish and
                wait['result']==(8 if pi else 32) and end['result']==ret['result']==0 and
                ret['after']==h and ret['before']==1, 'retry wait, lower success and actual public owner')
        if not pi:
            require(not any(e['kind'] in (2,3) and e['lock'] in (lock_a,lock_b) and
                            t['L2','held_B']['ns']<=e['ns']<=max(finish,t['L1','after_A_unlock']['ns'])
                            for e in events), 'native retry donation')
        timeline.append(dict(case=case,attempt=2,waiter=h,owner=lo,lock=hex(lock_a),
                             begin_ns=wait['ns'],return_ns=ret['ns'],returned_owner=ret['after']))
    t=entries['fatal'];h=t['H','attempt']['tid']
    require(not any(e['waiter']==h and e['lock']==single and e['kind'] in (1,13) for e in events),
            'killable is not attributed as interruptible')
    summary['joined']=timeline
    if pi and revision=='fixed':
        def change(case,lock,owner,waiter,kind,old,new,lower,upper,history_waiter=None):
            t=entries[case]; owner_id=next(v['tid'] for (role,_),v in t.items() if role==owner)
            donor=next(v['tid'] for (role,_),v in t.items() if role==waiter) if waiter else 0
            prior=next(v['tid'] for (role,_),v in t.items() if role==(history_waiter or waiter))
            matches=[e for e in events if e['kind']==kind and e['lock']==lock and e['backend']==lock and
                e['owner']==owner_id and e['donor']==donor and e['waiter']==prior and e['before']==old and e['after']==new and
                t[lower]['ns']<=e['ns']<=t[upper]['ns']]
            require(matches,f'{case} effective priority {owner} {old}->{new} donor={donor}')
        change('cancel',single,'L','W',2,19,39,('H','signal'),('L','after_H_exit'))
        change('cancel',single,'L',None,3,39,79,('W','signal'),('L','after_W_exit'),'W')
        change('chain_cancel',lock_a,'L1',None,3,19,79,('H','signal'),('L1','after_cancel'),'H')
        change('chain_cancel',lock_b,'L2','L1',2,19,79,('H','signal'),('L2','after_cancel'))
        change('chain_cancel',lock_b,'L2',None,3,79,89,('L2','before_B_unlock'),('L2','after_B_unlock'),'L1')
        if retry:
            change('chain_retry',lock_b,'L2','L1',2,89,79,('L1','attempt_B'),('L2','first_donation'))
            for prefix in ('', 'retry_'):
                change('chain_retry',lock_a,'L1','H',2,79,19,('H',prefix+'attempt_A'),('L1',prefix+'full_chain'))
                change('chain_retry',lock_b,'L2','L1',2,79,19,('H',prefix+'attempt_A'),('L2',prefix+'full_chain'))
            change('chain_retry',lock_a,'L1',None,3,19,79,('H','signal'),('L1','after_cancel'),'H')
            change('chain_retry',lock_b,'L2','L1',2,19,79,('H','signal'),('L2','after_cancel'))
            change('chain_retry',lock_b,'L2',None,3,19,89,('L2','before_B_unlock'),('L2','after_B_unlock'),'L1')
            change('chain_retry',lock_a,'L1',None,3,19,79,('L1','before_A_unlock'),('L1','after_A_unlock'),'H')
    return summary
