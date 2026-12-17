"""Generate the two acceptance charts from the verified key tables only."""
import argparse
from html import escape
from math import ceil
from pathlib import Path
import shutil
import subprocess
from acceptance import check,read,index,pct,PRIMARY,ASSIST,LARGE

def chart(folder,service=False):
    ids=ASSIST if service else PRIMARY
    focus='service_focus' if service else 'primary'
    data={r['id']:r for r in read(folder/'key-cases.csv') if r[focus]=='1'}
    effects=index([r for r in read(folder/'key-effects.csv') if r[focus]=='1'],
                  ('id','base','test','metric'))
    arms='NFL' if service else 'NF'
    colors={'N':'#637a90','F':'#007468','L':'#7446a5'}
    label={'N':'原生 N','F':'默认 F','L':'服务 L'}
    navy='#102a43'
    sub='#425e70'
    border='#d6e1e8'
    red='#a3331f'
    h=318+len(ids)*121
    width=1680
    title='辅助服务对双读者等待的影响' if service else '相同持锁工作量下的三类锁等待时延'
    svg=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{h}" viewBox="0 0 {width} {h}">',
         '<rect width="100%" height="100%" fill="#ffffff"/>',
         f'<title>{title}</title>',
         '<g font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif">']
    def text(x,y,s,size=21,fill=navy,weight=400,align='start'):
        svg.append(f'<text x="{x}" y="{y}" text-anchor="{align}" fill="{fill}" font-size="{size}" font-weight="{weight}">{escape(str(s))}</text>')
    def box(x,y,w,height,fill):
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{height}" fill="{fill}"/>')
    def line(x,y,x2,y2,c=border,z=1):
        svg.append(f'<line x1="{x}" y1="{y}" x2="{x2}" y2="{y2}" stroke="{c}" stroke-width="{z}"/>')
    text(42,38,'KERNADAPT    /    PROJ63     ·     LINUX 6.18     ·     QEMU / KVM',18,'#006657',700)
    text(42,92,title,41,navy,700)
    text(1634,48,'12 个配对冷启动区组',23,navy,700,'end')
    text(1634,88,'每次启动每场景 1,024 次争用    ·    480 万次递推    ·    idle=poll',20,sub,400,'end')
    line(42,119,1636,119,navy,2)
    text(43,157,'锁与场景',22,navy,700)
    text(240,157,'实现',22,navy,700)
    text(339,157,'P99 等待时延（ms）',22,navy,700)
    text(1033,157,'P50  /  P99（µs）',22,navy,700,'end')
    for k,arm in enumerate(arms[:-1]):
        mid=1200+286*k if service else 1338
        text(mid,157,f'{arm} → {arms[-1]} 配对降幅',22,navy,700,'middle')
        text(mid,187,'P50   /   P99',18,sub,400,'middle')
    axis=2*ceil(max(float(r[a+'_p99_ns']) for r in data.values() for a in arms)/2000000)
    for j in range(5):
        x=339+j*106
        text(x,187,f'{axis*j/4:g}',17,sub,400,'middle')
        line(x,198,x,198+121*len(ids),'#e0e8ef')
    failed=False
    for j,(i,batch) in enumerate(ids.items()):
        r=data[str(i)]
        check(int(r['loops'])==LARGE and r['study']==batch,'figure source mismatch')
        y=198+121*j
        line(42,y,1636,y)
        text(43,y+44,r['lock'],25,navy,700)
        text(43,y+78,r['case'],20,sub)
        for n,a in enumerate(arms):
            y1=y+(27+n*33 if service else 37+n*45)
            p99=float(r[a+'_p99_ns'])/1000
            p50=float(r[a+'_p50_ns'])/1000
            text(240,y1+7,label[a],20,colors[a],700)
            bar=p99*424/(axis*1000)
            box(339,y1-8,bar,16,colors[a])
            text(1033,y1+7,f'{p50:,.2f}  /  {p99:,.2f}',20,navy,700 if a==arms[-1] else 400,'end')
        for k,a in enumerate(arms[:-1]):
            center=1200+286*k if service else 1338
            for m,off,anc in [('p50',-12,'end'),('p99',12,'start')]:
                info=effects[str(i),a,arms[-1],m]
                val=pct(info['median_pct'])
                mark='' if info['timing_pass']=='True' else '＊'
                failed |= bool(mark)
                text(center+off,y+53,val+mark,22,
                     red if float(info['median_pct'])<0 else '#006657',700,anc)
            text(center,y+52,'/',21,sub,400,'middle')
            text(center,y+86,'P99 改善 '+info['improved']+'/12 组',18,sub,400,'middle')
    bottom=198+121*len(ids)
    line(42,bottom,1636,bottom,navy,2)
    note='＊ 表示该项未通过计时检验。' if failed else '图中各项对照均已通过计时检验。'
    text(43,bottom+38,'条形长度表示 P99。正值表示等待缩短，负值表示等待延长。'+note+'各项都保留全部 12 个区组。',19,sub)
    message=('rwsem 来自 stress，线程态 rwlock 来自 accept。L 与 F 的锁实现相同，L 额外启用绑定到 CPU2 的 FIFO50 服务线程。' if service else
             'mutex 来自 stress，四项读写锁来自 accept。两批使用同一组镜像。项目的 rwlock 接口仅适用于允许睡眠的线程。')
    text(43,bottom+76,message,19,sub)
    svg+=['</g></svg>']
    name='service' if service else 'primary'
    (folder/(name+'.svg')).write_text('\n'.join(svg)+'\n')
    if shutil.which('gdk-pixbuf-thumbnailer'):
        subprocess.run(['gdk-pixbuf-thumbnailer','-s',str(width),folder/(name+'.svg'),
                        folder/(name+'.png')],check=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    args=p.parse_args()
    chart(args.folder)
    chart(args.folder,True)
