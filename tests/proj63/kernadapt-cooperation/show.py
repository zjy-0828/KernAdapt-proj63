#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compact terminal views of verified records. No guest or online access needed."""
import argparse
from collections import Counter
import io
import json
from pathlib import Path
import sys
from contextlib import redirect_stdout
from summary_data import DATA,check,digest,load_csv

VIEWS=('trace','mutex','stream','readers','control')
RULE='-'*86


def title(name):
    print('KernAdapt  |  Linux 6.18  |  6-vCPU KVM  |  '+name)
    print(RULE)


def get(path,key):
    def matches(r):
        return all(r[k]==str(v) for k,v in key.items())
    rec,=[r for r in load_csv(path) if matches(r)]
    return rec


def trace(data):
    w=data/'witness'
    key=dict(boot='chain-K4',index='0')
    row=get(w/'mutex.csv',key)
    actors={r['role']:r for r in load_csv(w/'actors.csv') if r['boot']==key['boot']}
    serial=get(w/'boots.csv',dict(boot=key['boot']))['serial']
    seq=[r for r in load_csv(w/'timeline.csv') if all(r[k]==v for k,v in key.items())]
    def event(label,owner=''):
        items=[r for r in seq if r['label']==label and (not owner or r['owner']==actors[owner]['tid'])]
        check(len(items)==1,'non-unique marker '+label)
        return items[0]
    grant=event('write')
    nest=event('nest_dsq')
    check((grant['owner'],grant['obirth'],grant['waiter'],grant['wbirth'])==
          (actors['L']['tid'],actors['L']['birth'],actors['X']['tid'],actors['X']['birth']),
          'actor drift')
    check(len({int(x,16) for x in (row['a'],row['ab'],grant['lock'],grant['backend'],nest['lock'])})==1 and
          row['b']==row['bb'] and row['a']!=row['b'],'wrong object')
    check(row['prio_x']==row['prio_l']=='19' and row['cls_x']==row['cls_l']=='3' and
          row['after_l']==row['after_x']=='120' and row['ac_x']==row['ac_l']=='2' and
          int(row['h_rc'])==4 and int(row['x_wake_mask'])==int(nest['mask']),'wrong donation')
    title('Dual mutex  /  chain-K4  /  diagnostic')
    print('qa3/chain-K4   index=0   lock A=0x'+row['a']+'   lock B=0x'+row['b'])
    print('TID@birth(ns)  '+'   '.join(k+' '+actors[k]['tid']+'@'+actors[k]['birth'] for k in 'LXHM'))
    print()
    print('  delta us    record          kernel / scheduler observation')
    last=-1
    def show(k,msg,owner=''):
        nonlocal last
        r=event(k,owner)
        at=int(r['relative_ns'])
        check(at>last,'order changed')
        last=at
        print(f'{at/1000:10.3f}    {k:<16}{msg}')
    show('l_held','L holds A after mutex_trylock')
    show('x_b_held','X holds B')
    show('bridge','PI observer verifies the X -> A -> L edge')
    show('x_block','X sleeps on A')
    def pi(label,role,actor):
        q=event(label,role)
        name='RT' if int(q['after'])<100 else 'EXT'
        show(label,f"{actor} -> {role}: {q['before']} -> {q['after']} ({name})",role)
    pi('pi_2','X','H waits on B')
    pi('pi_2','L','X waits on A')
    show('h_signal','H cancellation requested')
    pi('pi_3','X','H priority withdrawn on B')
    pi('pi_9','L','H priority withdrawn on A')
    show('h_return','H returns -EINTR; X still needs A')
    show('write',f"L slice: {int(grant['before'])/1e6:.1f} -> {int(grant['after'])/1e6:.1f} ms (credit only)")
    show('release','L enters mutex_unlock(A)','L')
    show('nest_dsq',f"X mask=0x{int(nest['mask']):x}  anchor={nest['anchor']}  DSQ target={nest['selected']}")
    show('l_drop','L returns from mutex_unlock(A)')
    show('m_start','M starts on vCPU '+actors['M']['cpu'])
    show('m_end','M completes its work')
    show('x_switch','X first runs on vCPU '+row['x_switch_cpu'])
    show('x_got','X acquires A on vCPU '+row['x_got_cpu'])
    show('x_b_drop','X has released both locks')
    print(RULE)
    print('serial SHA-256  '+serial)
    print('First diagnostic sample only. Separate measurement guest for latency.')


class Study:
    def __init__(self,folder):
        self.a={(r['scene'],r['arm'],r['metric']):r for r in load_csv(folder/'arms.csv')}
        self.p={(r['scene'],r['pair'],r['metric']):r for r in load_csv(folder/'pairs.csv')}
    def value(self,scene,arm,metric,stat='median'):
        q=self.a[scene,arm,metric]
        check(int(q['n'])==12,'not all blocks')
        return float(q[stat])
    def change(self,scene,move,metric):
        q=self.p[scene,move,metric]
        check(int(q['n'])==12,'incomplete paired differences')
        return float(q['median']),int(q['improved']),q['qualified']


def mutex(data):
    z=Study(data/'report')
    title('Residual dependency  /  K0-K5')
    print('12 balanced blocks | 256 warm + 1,024 measured / boot | medians of boot values')
    print('CHAIN   H -> B -> X -> A -> L   |   H cancels   |   M competes on vCPU 1')
    print()
    print('Mode       X P50 ms   X P99 ms   L P50 ms   M P50 ms    grants    placed   X on L')
    for i,mode in enumerate(['PI','observe','Boost','Nest','both','no link']):
        arm=f'K{i}'
        v=lambda k:z.value('chain',arm,k)/1e6
        action=lambda k:f"{int(z.value('chain',arm,k,'sum')):,}" if i else '-'
        cols=['t.wait.p50','t.wait.p99','t.owner.p50','t.M_finish.p50']
        def cell(k):
            qualified=z.a['chain',arm,k]['qualified']
            check(qualified in ('1','0'),'missing timing qualification')
            return f"{v(k):10.3f}"+(' ' if qualified=='1' else '*')
        same=z.value('chain',arm,'m.same_pct')
        print(f"{arm} {mode:<7}"+''.join(cell(k) for k in cols)+
              f"{action('a.write'):>9} {action('a.nest_dsq'):>9} {same:6.1f}%")
    print('K5 keeps original candidates only. Action counts include warm-ups. X on L = same vCPU.')
    print()
    print('Baseline -> mode        X wait P50       L work P50      M finish P50    (wins / 12)')
    for move in ('K0/K1','K1/K2','K1/K3','K2/K4','K3/K4','K5/K4','K0/K4'):
        line=move.replace('/',' -> ').ljust(18)
        for k in ('t.wait.p50','t.owner.p50','t.M_finish.p50'):
            gain,wins,ok=z.change('chain',move,k)
            check(ok in ('0','1'),'missing paired timing gate')
            line+=f"{gain:+9.2f}%{' ' if ok=='1' else '*'} {wins:2}/12 "
        print(line.rstrip())
    print('Positive = faster. * Timing gate failed, descriptive only. See gates.csv.')
    print(RULE)
    print('QUIET   regular acquisition, no M   |   same-vCPU first run and acquisition')
    for arm in ('K1','K3','K5'):
        score=lambda k:z.value('quiet',arm,'m.'+k,'sum')
        print(f"{arm}   first {score('first_same'):6,.0f} / {score('samples'):,.0f}   "
              f"acquire {score('got_same'):6,.0f} / {score('samples'):,.0f}   "
              f"X migrations {score('X_migrations'):6,.0f}")
    _,_,qualified=z.change('quiet','K1/K3','t.wait.p50')
    check(qualified in ('0','1'),'missing quiet qualification')
    print('K1 vs K3 timing gate '+('passed' if qualified=='1' else 'failed')+
          '. X resets to vCPU 2. No physical cache claim.')

def stream(data):
    z=Study(data/'report')
    title('Periodic FIFO arrivals  /  no cancellation')
    print('12 blocks | 30 guest seconds / boot | medians of per-boot rates, gaps and counts')
    print('Ordinary = L + X + Y. H = periodic FIFO80. M = background. Gap includes window edges.')
    for scene,desc in [('periodic','22 ms period, M active'),('hot','9 ms period, no M')]:
        print()
        print(scene.upper()+'   '+desc)
        print('Arm   ordinary/s     H/s    M units/s   M gap ms    same CPU    migrations   switches')
        for i in range(6):
            arm=f'K{i}'
            v=lambda k:z.value(scene,arm,'m.'+k)
            back=(f"{v('M_rate'):11.2f}{v('M_max_gap')/1e6:11.3f}" if scene=='periodic'
                  else f"{'-':>11}{'-':>11}")
            print(f"{arm}  {v('ordinary_rate'):12.2f}{v('H_rate'):8.2f} {back}"
                  f"{v('same_pct'):11.2f}%{v('migrations'):14,.1f}{v('switches'):11,.1f}")
        print('Ordinary throughput, paired change (improved blocks)')
        for group in (('K0/K1','K1/K2','K1/K3'),('K2/K4','K3/K4','K5/K4'),('K0/K4',)):
            pieces=[]
            for move in group:
                gain,win,_=z.change(scene,move,'m.ordinary_rate')
                pieces.append(f"{move.replace('/','->')} {gain:+8.2f}% ({win:2}/12)")
            print('   '.join(pieces))
    print(RULE)
    print('K0 PI | K1 observe | K2 Boost | K3 Nest | K4 both | K5 both without PI-added links')
    print('Same CPU = previous end-of-work vCPU matches the next acquisition vCPU.')
    print('WSL host and guest clocks can disagree. No physical cache or bare-metal inference.')


def readers(data):
    z=Study(data/'report')
    title('Two registered readers  /  writer W')
    print('12 blocks | 256 warm + 1,024 measured / boot | medians of per-boot values')
    print('F default PI   O observe   C bounded EXT reader service   L FIFO50 helper')
    print()
    print('Lock / load   Arm    W P50 ms   W P99 ms   R1 work ms   C grants   L jobs    L CPU ms')
    for n in ('r8-ext','r9-ext','r8-fifo','r9-fifo'):
        label=('rwsem' if n[1]=='8' else 'rwlock')+' '+n[3:].upper()
        for arm in 'FOCL':
            v=lambda k:z.value(n,arm,k)
            def timeval(key):
                tag='*' if z.a[n,arm,key]['qualified']=='0' else ' '
                return f'{v(key)/1e6:9.3f}'+tag
            grants=f"{v('a.peer_grants'):,.1f}" if arm in 'OC' else '-'
            print(f"{label:12}   {arm}  {timeval('t.wait.p50')} {timeval('t.wait.p99')}  "
                  f"{timeval('t.R1_work_wall.p50')} {grants:>10}{v('m.jobs'):9,.1f}"
                  f"{v('m.helper_cpu')/1e6:12.3f}".rstrip())
    print(RULE)
    print('W P50 paired reduction            O -> C           F -> C           F -> L')
    for n in ('r8-ext','r9-ext','r8-fifo','r9-fifo'):
        label=('rwsem' if n[1]=='8' else 'rwlock')+' '+n[3:].upper()
        pieces=[]
        for move in ('O/C','F/C','F/L'):
            gain,win,ok=z.change(n,move,'t.wait.p50')
            pieces.append(f"{gain:+7.2f}%{' ' if ok=='1' else '*'} {win:2}/12")
        print(label.ljust(28)+'   '.join(pieces))
    print('* Timing gate failed, descriptive only. Counts and helper CPU include warm-ups.')
    print('Positive = faster. C does not create a second PI donation. rwlock = thread API only.')


def control(data):
    folder=data/'control-report'
    tally={(r['scene'],r['arm']):r for r in load_csv(folder/'tallies.csv')}
    decisions=[v for v in load_csv(folder/'decisions.csv') if v['phase']=='blocks' and v['arm']=='C']
    check(len(decisions)==84,'missing choices')
    title('Held-out loads  /  sealed decisions')
    print('A default PI   B fixed enhanced   C adaptive   |   12 choices per workload')
    print('One prior observation, three sealed choices, three target boots, one confirmation.')
    print()
    print('Workload      A    B    C selected             default  keep  revert   actual confirm')
    for n in ('residual','handoff','short','clients','long-read','fifo-read','idle-read'):
        items=[v for v in decisions if v['scene']==n]
        def counts(key):
            return ' '.join(f'{k}x{v}' for k,v in sorted(Counter(x[key] for x in items).items()))
        c=tally[n,'C']
        fixed,=[k[9:] for k,v in tally[n,'B'].items() if k.startswith('selected_') and int(v)]
        check(len(items)==12 and all(v['applied_next']==v['recommended_next'] for v in items),'rollback')
        print(f"{n:12}  K0   {fixed:3}  {counts('chosen'):<22}  {c['result_default']:>5}"
              f" {c['result_keep']:>6} {c['result_rollback']:>6}     {counts('applied_next')}")
    print('K0 default | K2 Boost | K3 Nest | K4 both | C reader grant | L FIFO50 helper')
    print()
    if (folder/'segment-tallies.csv').exists():
        print('Counts only. Each workload: 9 blocks before host restart + 3 after. No pooled times.')
    else:
        print('Counts only. No pooling of latency across workloads.')
    print('Strategy       helper boots   zero-job boots    jobs   SCX boots   regression flags')
    for arm in 'ABC':
        total=lambda k:sum(int(r[k]) for (n,a),r in tally.items() if a==arm)
        print(f"   {arm}        {total('service'):11} {total('unused_service'):16} {total('jobs'):10,}"
              f" {total('lockcoop'):10} {total('regression'):16}")
    fail=json.loads((data/'analyses/control-recovery.json').read_text())
    check(fail['error']=='EMFILE' and fail['postflight']=='block' and fail['applied']=='K0' and
          not fail['attached'] and fail['end_state']=='disabled' and fail['fair'] and not fail['jobs'],
          'recovery not confirmed')
    print(RULE)
    print('Independent startup fault: EMFILE -> blocked, never attached -> fresh K0 / FAIR')
    print('Recovery serial  '+fail['serial'])
    print('C includes an extra profile boot; confirmation is separate. See control-report/.')


def render(view,data):
    with io.StringIO() as buffer,redirect_stdout(buffer):
        {'trace':trace,'mutex':mutex,'stream':stream,'readers':readers,'control':control}[view](data)
        text=buffer.getvalue()
    check(text.isascii() and len(text.splitlines())<=47 and
          max(len(v) for v in text.splitlines())<94,'output would wrap or scroll')
    return text


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('view',choices=VIEWS)
    a=p.parse_args()
    sys.stdout.write(render(a.view,DATA))
