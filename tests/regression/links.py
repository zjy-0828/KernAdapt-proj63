"""Check the active judge navigation. Frozen, date-stamped study notes are separate."""
import re
from pathlib import Path
from urllib.parse import unquote
base=Path(__file__).resolve().parents[2]
docset=[base/f for f in ('README.md','NOTICE.md','proj63-Linux锁优先级传递.md','ATTRIBUTION-PROJ63.md')]
for d in ('kernel','scheduler','include','img','envr','docs/交接'):
    docset.extend((base/d).rglob('*.md'))
for name in ['原作与本届增量说明','第三方来源与许可证','测试与验收说明','AI辅助开发说明','已知问题与适用范围','环境配置与复现','参照作品与答辩素材']:
    docset.append(base/'docs'/f'{name}.md')
docset.extend([base/'log/README.md',base/'tests/cooperation/README.md', base/'tests/cooperation/cancel/README.md', base/'log/cooperation-cancel-v2/README.md'])
# These guides are included even when the export leaves original slides and video behind.
docset.extend(base/'docs'/name for name in (
    'README.md', 'README.en.md', 'faq.md', 'openharmony.md',
    '源码与文档对应关系.md', '项目文档.md'))
docset.append(base/'tests/lockcoop/openharmony-rk3568/README.md')
count=0
errors=[]
for path in docset:
    if path.name == "proj63-Linux锁优先级传递.md":
        page=path.read_text()
        anchors=re.findall(r'<a id="(sec\d+)"></a>', page)
        sections=re.findall(r'\]\(#(sec\d+)\)', page)
        if anchors!=sections or anchors!=[f"sec{x:02}" for x in range(2,20)]:
            errors.append((path.name,"design TOC / section IDs"))
    for link in re.findall(r'\]\(([^)\s]+)\)',path.read_text()):
        if '://' in link or link.startswith('#') or link.startswith('mailto:'):continue
        q=(path.parent/unquote(link.split('#')[0])).resolve()
        if not q.is_relative_to(base) or not q.exists(): errors.append((str(path.relative_to(base)),link))
        count+=1
if errors: raise SystemExit(f'broken local links: {errors}')
print('navigation:',len(docset),'documents,',count,'local links')
