#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Decode guest pmemsave records and check the kernel-side witnesses independently."""
from pathlib import Path
import re
import struct
import sys
from receipt import check, require

SAMPLE = """index warm l_held x_b_held h_try h_block h_signal h_return h_drop
x_try x_block x_sleep x_sleep_cpu x_switch x_switch_cpu x_switch_class x_wake_mask
d_try d_block d_signal d_return h_rc d_rc
prio_l prio_x cls_l cls_x after_l after_x ac_l ac_x steady_l steady_x
sc_l sc_x l_allow l_start l_end l_drop x_got x_got_cpu x_end x_drop x_b_drop
l_work l_gap x_sum m_go m_start m_end m_work m_gap
pi_up pi_down other_change x_sleep_count""".split()
SAMPLE += [f'{r}_{k}' for r in 'lxhdm' for k in ('cpu','switches','migrations')]


def records(raw, topic, hexes=()):
    out = []
    for line in raw.splitlines():
        tail = line.partition(topic + ' ')[2]
        if not tail:
            continue
        record = {}
        for name, value in re.findall(r'(\w+)=([^\s]+)', tail):
            require(name not in record, f'duplicate {topic} {name}')
            record[name] = (int(value, 16) if name in hexes else
                            int(value) if re.fullmatch('-?[0-9]+', value) else value)
        out.append(record)
    return out


def single(raw, topic, hexes=()):
    out, = records(raw, topic, hexes)
    return out


def decode(folder, raw, name, fields):
    prop = single(raw, 'KA_DUMP ' + name, ('addr',))
    chunk = struct.Struct('<' + 'Q' * len(fields))
    payload = (Path(folder)/(name+'.bin')).read_bytes()
    require(chunk.size == prop['stride'] and len(fields) == len(set(fields)) and
            len(payload) == prop['bytes'] == prop['rows'] * chunk.size, f'bad {name} schema')
    return [dict(zip(fields, r)) for r in chunk.iter_unpack(payload)]


def ordered(row, fields):
    val = [row[k] for k in fields.split()]
    require(val[0] > 0 and val == sorted(val), f'time order {fields} {val}')


def sample_check(folder, raw, cfg, mode):
    actors = records(raw, 'KA_ACTOR')
    k = cfg['kind']
    normal = 1 if mode == 'K0' else 2
    chain = k in (2,3,4)
    roles = {'L','X','H','D','M'} - {r for r,v in [('X',k==6),('D',k!=4),('H',k==5),('M',not cfg['bg'])] if v}
    members = {i:{r['role']:r for r in actors if r.get('first',0)==i}
               for i in range(cfg['n'] if cfg['flag'] else 1)}
    require(all(set(group)==roles for group in members.values()) and
            len(actors)==len({(r['tid'],r['birth']) for r in actors})==len(roles)*len(members), 'actor set')
    for r in actors:
        who = r['role']
        require(r['birth'] > 0 and r['normal'] == {'D':49, 'H':19}.get(who,120) and
                r['class'] == (3 if who in 'HD' else normal), f'actor {r}')
    obj = single(raw,'KA_LOCK',('a','ab','b','bb'))
    require(obj['a'] == obj['ab'] != obj['bb'] == obj['b'], 'F lock layout')
    rows = decode(folder,raw,'samples',SAMPLE)
    require(len(rows) == cfg['n'] + cfg['warm'], 'sample count')
    last = 0
    for i,s in enumerate(rows):
        require(s['index'] == i and s['warm'] == (i < cfg['warm']) and s['l_held'] > last, f'iteration {i}')
        last = max(s[x] for x in ('x_drop','h_return','l_drop','h_drop','x_b_drop','m_end'))
        ordered(s, 'l_held l_allow l_start l_end l_drop')
        if k != 6:
            ordered(s, 'l_held x_try x_sleep x_block l_allow l_start l_end x_got x_end x_drop')
            ordered(s, 'x_sleep x_switch x_got')
            require(s['x_wake_mask'] == cfg['mask'] and all(cfg['mask'] & 1 << s[z] for z in
                    ('x_sleep_cpu','x_switch_cpu','x_got_cpu')) and s['x_sleep_count'] >= 1, 'affinity')
            require(s['x_switch_class'] == (3 if k == 2 else normal), 'first X class')
            n = cfg['hot']
            wrap = max(0, s['l_work'] + n - (1<<32))
            require(s['x_sum'] == n*s['l_work'] + n*(n-1)//2 - (wrap<<32), 'shared data')
        if k != 5:
            ordered(s,'l_held h_try h_block l_allow')
            require(s['pi_up'] and s['pi_down'], 'missing PI')
            if k != 2:
                ordered(s,'h_block h_signal h_return l_allow')
                require(s['h_rc'] == 4 and not s['h_drop'], 'H cancellation')
            else:
                ordered(s,'x_drop h_return h_drop')
                require(not s['h_rc'] and not s['h_signal'], 'normal handoff')
        else:
            require(not (s['h_try'] or s['pi_up'] or s['pi_down']), 'unexpected PI')
        if k == 1:
            ordered(s,'h_block x_try x_block h_signal')
        if chain:
            ordered(s,'l_held x_b_held x_try x_block h_try')
            ordered(s,'x_drop x_b_drop')
        if k == 4:
            ordered(s,'h_block d_try d_block h_signal h_return d_signal d_return l_allow')
            require(s['d_rc'] == 4, 'D cancellation')
        for a,b,prio in [('prio','cls',120 if k==5 else 19),('after','ac',{2:19,4:49}.get(k,120)),
                         ('steady','sc',19 if k==2 else 120)]:
            for r in ('l','x') if k!=6 else ('l',):
                target = prio if r=='l' or chain else 120
                require(s[a+'_'+r] == target and s[b+'_'+r] == (normal if target==120 else 3), f'{a} {r} PI')
        if cfg['bg']:
            ordered(s,'l_start m_go m_start m_end')
            require(s['m_gap'] and s['m_cpu'], 'M progress')
    return members if cfg['flag'] else members[0], obj, rows


def load(folder):
    meta = check(folder)
    raw = (Path(folder)/'serial.log').read_text()
    cfg = single(raw, 'KA_CONFIG')
    require(cfg['class'] == (1 if meta['mode']=='K0' else 2) and
            cfg['diag'] == (meta['flavor']=='diag'), 'config')
    require(raw.count('KA_FINISHED clean=1') == 1, 'missing completion')
    return meta, raw, cfg


if __name__ == '__main__':
    for d in sys.argv[1:]:
        meta, raw, cfg = load(d)
        actors, locks, rows = sample_check(d,raw,cfg,meta['mode'])
        print(d, meta['mode'], cfg['kind'], len(rows), 'OK')
