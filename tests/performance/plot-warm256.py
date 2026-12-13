"""Render directly from the original six-pair CSV cross-checked against raw P99."""
import csv
import statistics
from pathlib import Path
import subprocess
import sys

root=Path(__file__).resolve().parents[2]
out=subprocess.check_output([sys.executable,str(Path(__file__).with_name("replay-warm256.py"))],text=True)
ratios=[]
rows=list(csv.reader((root/"docs/proj63/HISTORICAL_256K_P99.csv").read_text().splitlines()))[1:]
if len(rows)!=6: raise ValueError("pair count")
svg=['<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="590" viewBox="0 0 1024 590" role="img" aria-label="历史 256 KiB 暖文件六个区组等待 P99 和公平性代价">',
     '<rect width="1024" height="590" rx="18" fill="#f5f8fa"/><g font-family="Noto Sans CJK SC,Microsoft YaHei,sans-serif" fill="#16324c">',
     '<text x="44" y="54" font-size="29" font-weight="bold">暖文件 256 KiB · H 等锁 P99（毫秒）</text>',
     '<text x="44" y="91" font-size="18">历史 V4-U　/　每臂 128 个正例　/　每次取第 127 项</text>']
for x,lab,color in [(685,'原生 E','#627995'),(831,'候选 U','#087d71')]:
    svg.append(f'<rect x="{x}" y="44" width="18" height="18" fill="{color}"/><text x="{x+27}" y="60" font-size="19">{lab}</text>')
for i,(pair,old,new) in enumerate(rows):
    key,e,u,_=out.splitlines()[i].split()
    if (pair,round(float(old)*1e6),round(float(new)*1e6))!=(key,int(e),int(u)): raise ValueError("CSV drift")
    ratios.append(int(u)/int(e))
    y=127+i*58
    svg.append(f'<text x="48" y="{y+21}" font-size="18">第 {pair} 对</text>')
    for offset,value,color in [(0,old,'#627995'),(20,new,'#087d71')]:
        w=round(171*float(value),3)
        svg.append(f'<rect x="145" y="{y+offset}" width="{w}" height="14" rx="3" fill="{color}"/><text x="{154+w}" y="{y+offset+14}" font-size="17" fill="{color}">{float(value):.3f}</text>')
svg.extend(['<path d="M44 486 H980" stroke="#c5d2de"/>',
     f'<text x="44" y="525" font-size="23" font-weight="bold">配对比中位数 {statistics.median(ratios):.6f}　·　正例 P99 降低 {(1-statistics.median(ratios))*100:.2f}%</text>',
     '<text x="44" y="560" font-size="19" fill="#994215">负例中较慢后台线程速率仅为原生 75.54%，联合验收未通过。</text></g></svg>'])
print('\n'.join(svg))
