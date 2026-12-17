"""Draw latency-scaled bars and block dispersion from verified paired data."""
from html import escape
from math import ceil
import shutil
import subprocess
from acceptance import pct

def plot(dest,rows):
    navy='#102a43'
    dim='#42596a'
    grey='#647b90'
    teal='#006c60'
    purple='#69418b'
    muted='#d5e1e8'
    svg=['<svg xmlns="http://www.w3.org/2000/svg" width="1760" height="1040" viewBox="0 0 1760 1040">',
         '<title>Linux 原生锁与 KernAdapt 的等待时延对照</title>',
         '<rect width="1760" height="1040" fill="white"/>',
         '<g font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif">']
    def text(x,y,s,size=22,c=navy,b=400,align='start'):
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{c}" font-weight="{b}" text-anchor="{align}">{escape(str(s))}</text>')
    def line(x,y,X,Y,c=muted,w=1):
        svg.append(f'<line x1="{x}" y1="{y}" x2="{X}" y2="{Y}" stroke="{c}" stroke-width="{w}"/>')
    text(48,45,'KERNADAPT     /     PROJ63        ·        LINUX 6.18        ·        QEMU / KVM',19,teal,700)
    text(48,106,'六个竞争场景中的高优先级任务等待时延',43,navy,700)
    text(1712,48,'12 个配对冷启动区组',25,navy,700,'end')
    text(1712,96,'每组每场景计时 1,024 次，另有 256 次预热',21,dim,400,'end')
    line(48,134,1712,134,navy,2)
    text(48,176,'锁与竞争场景',23,navy,700)
    text(355,176,'配置',23,navy,700)
    text(493,176,'P99 等待时延（ms）',23,navy,700)
    text(1133,176,'P99（µs）',23,navy,700,'end')
    text(1324,176,'配对降幅',23,navy,700,'middle')
    text(1583,176,'12 组降幅分布',23,navy,700,'middle')
    text(1324,206,'相对原生锁',18,dim,400,'middle')
    text(1583,206,'最小值、中间 50% 和最大值',17,dim,400,'middle')
    limit=max(4,4*ceil(max(r[a+'_p99_ns'] for r in rows for a in ('N','target'))/4000000))
    allpairs=[z for r in rows for z in r['changes']]
    lo=min(0,10*(min(allpairs)//10)); hi=10*ceil(max(10,max(allpairs))/10)
    sx=lambda v:1458+250*(v-lo)/(hi-lo)
    for j in range(5):
        x=493+116*j
        text(x,208,f'{limit*j/4:g}',17,dim,400,'middle')
        line(x,222,x,882)
    for j,r in enumerate(rows):
        y=222+j*110
        a=r['target']
        c=teal if a=='F' else purple
        line(48,y,1712,y)
        text(48,y+34,r['lock']+'   '+r['scene'],23,navy,700)
        text(48,y+74,f"{r['loops']//10000} 万次    ·    {r['study']}  {r['id']:02}",20,dim)
        for k,arm,b in [(0,'N',grey),(1,'target',c)]:
            yc=y+33+42*k
            text(355,yc+8,'原生 N' if not k else ('默认 F' if a=='F' else '服务 L'),23,b,700)
            val=r[arm+'_p99_ns']/1000
            w=val*464/(1000*limit)
            svg.append(f'<rect x="493" y="{yc-10}" width="{w:.3f}" height="20" fill="{b}"/>')
            text(1133,yc+8,f'{val:,.2f}',24,navy,700 if k else 400,'end')
        tag='' if r['NT_pass']=='True' else '＊'
        text(1324,y+51,pct(r['NT_p99_pct'])+tag,32,c,700,'middle')
        text(1324,y+84,f"{r['NT_p99_improved']} / 12 组改善",18,dim,400,'middle')
        data=sorted(r['changes'])
        line(sx(data[0]),y+48,sx(data[-1]),y+48,c,2)
        line(sx((data[2]+data[3])/2),y+48,sx((data[8]+data[9])/2),y+48,c,12)
        for z in (data[0],data[-1]):
            line(sx(z),y+41,sx(z),y+55,c,2)
        text(1583,y+86,f"{data[0]:.1f}% 至 {data[-1]:.1f}%",19,dim,400,'middle')
    for z in (lo,(lo+hi)/2,hi):
        line(sx(z),221,sx(z),882,'#bccbd5',1)
        text(sx(z),906,f'{z:.0f}%',16,dim,400,'middle')
    line(48,882,1712,882,navy,2)
    text(48,937,'各组先计算相对原生锁的降幅，再取中位数。正值表示等待缩短。' + ('＊ 表示该配对未通过计时门槛。' if any(r['NT_pass']!='True' for r in rows) else ''),21,dim)
    text(48,978,'F 为默认配置。L 另启 CPU2 上的 FIFO50 服务线程。混合场景使用显式线程态 rwlock，服务实际派发 '+
         str(rows[-1]['jobs_all_boots_both_loads'])+' 次。',21,dim)
    text(48,1017,'stress 使用 idle=poll。extra 和 backend 使用默认空闲策略。图中时延仅指高优先级任务的获锁等待。',20,dim)
    svg+=['</g></svg>']
    (dest/'showcase.svg').write_text('\n'.join(svg)+'\n')
    if shutil.which('gdk-pixbuf-thumbnailer'):
        subprocess.run(['gdk-pixbuf-thumbnailer','-s','1760',dest/'showcase.svg',dest/'showcase.png'],check=True)
