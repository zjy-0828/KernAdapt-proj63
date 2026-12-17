"""Create a Chinese six-case table and report plot from complete paired CSVs."""
import argparse
import csv
from hashlib import sha256
from html import escape
import json
from math import ceil
from pathlib import Path
from statistics import median

CASES = {
    0: ('mutex','无竞争'), 1: ('mutex','优先级翻转'), 2: ('mutex','多等待者'),
    3: ('mutex','链式传递'), 4: ('mutex','单持有者'),
    21: ('rt_mutex','无竞争'), 22: ('rt_mutex','优先级翻转'), 23: ('rt_mutex','单持有者'),
}
for k, offset in [('rwsem',5),('rwlock',13)]:
    for j, text in enumerate(('无竞争','写等写','读等写','写等单读者','写等双读者',
                              '混合竞争','写等写＋干扰','双读者＋双干扰')):
        CASES[j+offset]=(k,text)
for j,k in enumerate(('rwsem','rwlock')):
    CASES[24+j*2]=(k,'双读者＋M0')
    CASES[25+j*2]=(k,'双读者＋M1')


for j,k in enumerate(('rwsem','rwlock')):
    CASES[28+j]=(k,'两写者等写')
    CASES[30+j]=(k,'两写者等写＋M0')


def report(root, target, loops, ids, dest, title, note, pilot=False):
    def data(filename):
        with (root/filename).open() as f:
            return [r for r in csv.DictReader(f) if int(r['loops']) == loops and int(r['id']) in ids]
    if len(ids)!=len(set(ids)) or target in 'NP':
        raise ValueError('duplicate rows or control as candidate')
    levels={(int(r['id']),r['arm']):r for r in data('levels.csv')}
    pairs={(int(r['id']),r['base'],r['metric']):r for r in data('paired.csv') if r['test']==target}
    flags={}
    labels=CASES.copy()
    if not pilot:
        q=json.loads((root/'qualification.json').read_text())
        if q['run']['signatures']['N'].get('extra_medium'):
            for i in (2, 3, 10, 18):
                family, case = labels[i]
                labels[i]=(family, case + '＋M0')
        if not q.get('complete'):
            raise ValueError('incomplete run')
        if q['paired_sha256'] != sha256((root/'paired.csv').read_bytes()).hexdigest():
            raise ValueError('qualification and paired table differ')
        flags={(r['id'],r['base']):r['formal_ready'] for r in q['comparisons']
               if r['loops']==loops and r['test']==target}
    count=int(levels[ids[0],'N']['boots'])
    if not pilot and count!=12:
        raise ValueError('12 complete blocks required')
    for i in ids:
        for arm in ('N','P',target):
            r=levels[i,arm]
            if int(r['boots'])!=count or int(r['samples'])!=count*(1024 if loops else 10000):
                raise ValueError(f'unexpected sample budget for {i}/{arm}')
    def metric(i,arm,k):
        return float(levels[i,arm][k])/1000
    def changes(i,b,k):
        r=pairs[i,b,k]
        vals=list(map(float,r['each_pct'].split()))
        if (len(vals)!=count or median(vals)!=float(r['median_pct']) or
            float(r['base_median_ns'])/1000!=metric(i,b,k) or
            float(r['test_median_ns'])/1000!=metric(i,target,k)):
            raise ValueError(f'inconsistent pair {i}/{b}/{k}')
        return vals
    def shift(i,b,k):
        result=median(changes(i,b,k))
        return f'{result:+.2f}%' + ('' if pilot or flags[i,b] else '*')
    # Validate every recorded comparison even when only N is displayed.
    captions=['锁类型','测试场景','原生 N 时延',f'配置 {target} 时延','相对原生降幅']
    markdown=['| '+' | '.join(captions)+' |','|---|---|---:|---:|---:|']
    for i in ids:
        row=list(labels[i])
        for a in ('N',target):
            row.append(' / '.join(f'{metric(i,a,k):.2f}' for k in ('p50','p99')))
        row.append(' / '.join(shift(i,'N',k) for k in ('p50','p99')))
        for k in ('p50','p99'):
            shift(i,'P',k)
        markdown.append('| '+' | '.join(row).replace('*','＊')+' |')
    legend=('预检数据，未进入正式汇总。' if pilot else
            '星号表示该对照未全部通过完整性、稳定性或读钟门槛。')
    markdown+=['',f'时延单位为 µs，各列依次为 P50 / P99。{count} 个区组全部纳入。{legend}降幅为区组配对变化的中位数，负值表示等待变长。']
    dest.parent.mkdir(exist_ok=True,parents=True)
    dest.with_suffix('.md').write_text('\n'.join(markdown)+'\n')
    h=305+len(ids)*112
    svg=[f'<svg xmlns="http://www.w3.org/2000/svg" width="1680" height="{h}" viewBox="0 0 1680 {h}">',
         '<rect width="100%" height="100%" fill="#ffffff"/>',
         f'<title>{escape(title)}</title><desc>{escape(note)}。{escape(legend)}</desc>',
         '<g font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif">']
    navy='#102c40'
    blue='#036b72'
    red='#aa3a1d'
    secondary='#455f72'
    def text(x,y,t,sz=22,anchor='start',color=navy,weight=400):
        svg.append(f'<text x="{x}" y="{y}" font-size="{sz}" text-anchor="{anchor}" fill="{color}" font-weight="{weight}">{escape(str(t))}</text>')
    def line(x,y,X,Y,col='#dbe3e9',weight=1):
        svg.append(f'<line x1="{x}" x2="{X}" y1="{y}" y2="{Y}" stroke="{col}" stroke-width="{weight}"/>')
    text(44,57,title,37,weight=700)
    text(44,104,note,21,color=secondary)
    text(1634,55,'预检' if pilot else f'{count} 个配对区组',23,'end',blue,700)
    text(1634,101,'客体单调时钟  /  µs',20,'end',secondary)
    line(42,127,1638,127,navy,2)
    for x,caption in [(44,'测试场景'),(282,'指标'),(533,'原生 N'),(755,f'配置 {target}')]:
        text(x,171,caption,24,'end' if x>300 else 'start',navy,700)
    maximum=max(10,max(abs(x) for i in ids for k in ('p50','p99') for x in changes(i,'N',k)))
    step=ceil(maximum/10)*10
    mid=1135
    radius=300
    text(mid,162,'相对原生降幅',24,'middle',navy,700)
    text(1634,171,'配对中位数',24,'end',navy,700)
    for sign in (-1,0,1):
        x=mid+radius*sign
        text(x,201,str(sign*step)+'%',18,'middle',secondary)
        line(x,213,x,h-92,'#95a9b8' if not sign else '#dbe3e9',1.4)
    line(42,212,1638,212)
    for j,i in enumerate(ids):
        y=212+j*112
        family,case=labels[i]
        text(44,y+45,family,23,weight=700)
        text(44,y+82,case,19,color=secondary)
        for k,yy in [('p50',y+44),('p99',y+86)]:
            text(282,yy,k.upper(),22,color=secondary)
            for x,a in zip((533,755),('N',target)):
                text(x,yy,f'{metric(i,a,k):.2f}',24,'end',navy,600 if a==target else 400)
            vals=changes(i,'N',k)
            m=median(vals)
            Y=yy-8
            for t,v in enumerate(vals):
                X=mid+radius*v/step
                dy=(t-(count-1)/2)*2.45
                svg.append(f'<circle cx="{X:.2f}" cy="{Y+dy:.1f}" r="3.4" fill="#7394ac"><title>区组 {t+1}  {v:+.2f}%</title></circle>')
            X=mid+radius*m/step
            col=blue if m>=0 else red
            svg.append(f'<path d="M{X} {Y-8} l8 8 -8 8 -8 -8z" fill="{col}" stroke="white" stroke-width="1.5"/>')
            text(1634,yy,shift(i,'N',k),23,'end',col,700)
        line(42,y+112,1638,y+112)
    text(44,h-53,'圆点表示各区组降幅，菱形表示中位数。正值表示等待缩短，负值表示等待变长。'+legend,19,color=secondary)
    text(44,h-20,'每次冷启动按最近秩计算分位数，再取各次启动的中位数。显式线程态 rwlock 仅用于允许睡眠的调用点。',19,color=secondary)
    svg.append('</g></svg>')
    dest.with_suffix('.svg').write_text('\n'.join(svg)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stats',type=Path)
    p.add_argument('target')
    p.add_argument('loops',type=int)
    p.add_argument('output',type=Path)
    p.add_argument('title')
    p.add_argument('note')
    p.add_argument('ids',type=int,nargs='+')
    p.add_argument('--pilot',action='store_true')
    a=p.parse_args()
    report(a.stats,a.target,a.loops,a.ids,a.output,a.title,a.note,a.pilot)
