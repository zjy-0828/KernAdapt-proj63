#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check the two illustrated observations and the transcripts beside real screenshots."""
import struct
import sys
from xml.etree import ElementTree as ET
from show import VIEWS, DATA, get, render
from summary_data import HERE, check, load_csv

FIG=HERE.parents[2]/'docs/img/architecture'


def figure(name):
    tree=ET.parse(FIG/(name+'.svg'))
    root=tree.getroot()
    ids=[v.attrib['id'] for v in root.iter() if 'id' in v.attrib]
    check(len(ids)==len(set(ids)) and len(root.findall('{*}title'))==1 and
          len(root.findall('{*}desc'))==1 and root.get('viewBox'),'figure metadata')
    for v in root.iter():
        check(v.tag.split('}')[-1] in ('svg','defs','path','g','marker','title','desc','style',
                'rect','text','circle','line','polygon','ellipse','tspan'),'unexpected SVG object')
        check(all(not k.startswith('on') and 'href' not in k for k in v.attrib),'unbound SVG content')
    return tree


def strings(tree):
    return [''.join(x.itertext()).strip() for x in tree.findall('.//{*}text')]


def verify():
    witness=DATA/'witness'
    overview=strings(figure('proj63'))
    check(all(k in overview for k in ('mutex','rwsem','线程态 rwlock','LockBoost','LockNest')),
          'architecture labels')
    policy=strings(figure('control'))
    check(all(k in policy for k in ('A','B','C','RuntimeGuard','独立确认')),'policy labels')
    chain=figure('chain')
    actual=[x.text for x in chain.findall('.//{*}text') if x.get('class')=='clock']
    chosen='l_held x_try bridge pi_2 pi_2 h_signal pi_3 pi_9 h_return write release nest_dsq m_start m_end x_switch x_got x_b_drop'.split()
    rows=[r for r in load_csv(witness/'timeline.csv') if r['boot']=='chain-K4' and r['index']=='0']
    timeline=[]
    for r in rows:
        if chosen and r['label']==chosen[0]:
            timeline.append(f"{int(r['relative_ns'])/1000:.3f}")
            chosen.pop(0)
    check(not chosen and actual==timeline,'illustrated times differ from recorded events')
    w=get(witness/'readers.csv',dict(boot='r8-both-C',index=0))
    a=get(witness/'peer.csv',dict(boot='r8-both-C',epoch=1))
    check(w['r0_tid']==a['primary'] and w['r1_tid']==a['peer'] and w['sem']==a['sem'] and
          w['r0_prio']==a['primary_prio']=='19' and w['r1_prio']==a['peer_prio']=='120'
          and int(w['r1_pi19'])==0 and int(a['action'])==2,'reader identity')
    reader=figure('readers')
    text=' '.join(strings(reader))
    t=int(w['h_try'])
    spans=[(int(w[u])-t,int(w[v])-t) for u,v in [('h_try','h_return'),('r0_pi19','r0_restore'),
                  ('r1_begin','r1_end'),('m1_start','m1_end')]]
    bars=reader.findall('.//{*}g[@id="time"]//{*}rect')
    check(len(bars)==len(spans),'missing observed interval')
    for i,((start,end),bar) in enumerate(zip(spans,bars)):
        check(abs(float(bar.get('x'))-620-start*17/1e6)<.006 and
              abs(float(bar.get('width'))-(end-start)*17/1e6)<.006,'bar geometry')
        if i<3:
            check(f'{(end-start)/1e6:.3f} ms' in text,'interval length')
    label=f"{(int(a['ns'])-t)/1e6:.3f}–{(int(a['end'])-t)/1e6:.3f} ms"
    check(label in text and f"{(int(a['after'])-int(a['before']))/1e6:.1f} ms" in text,
          'reader grant annotation')
    print('Figure labels match the 17 chain events and 4 reader intervals')


def screenshots(names):
    p=DATA/'screens'
    for name in names:
        b=(p/(name+'.png')).read_bytes()
        check(b[:8]==b'\x89PNG\r\n\x1a\n' and b[12:16]==b'IHDR','not a PNG')
        width,height=struct.unpack('>II',b[16:24])
        check(width>=900 and height>=360,'unexpected capture size')
        check(render(name,DATA).encode()==(p/(name+'.txt')).read_bytes(),'transcript drift '+name)
        print(name,width,height,'transcript matched')


if __name__=='__main__':
    verify()
    screenshots(['trace'] if '--quick' in sys.argv else VIEWS)
