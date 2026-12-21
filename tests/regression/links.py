"""Check the active judge navigation. Frozen, date-stamped study notes are separate."""
import re
from pathlib import Path
from urllib.parse import unquote
base=Path(__file__).resolve().parents[2]
docset=[base/f for f in ('README.md','NOTICE.md','proj63-Linux锁优先级传递.md','ATTRIBUTION-PROJ63.md')]
docset.extend([base/'tests/README.md',base/'docs/proj63/JUDGE_QUICKSTART.zh.md'])
for d in ('kernel','scheduler','include','img','envr','docs/交接'):
    docset.extend((base/d).rglob('*.md'))
for name in ['原作与本届增量说明','第三方来源与许可证','测试与验收说明','AI辅助开发说明','已知问题与适用范围','环境配置与复现','第三方依赖与工具说明']:
    docset.append(base/'docs'/f'{name}.md')
docset.append(base/'docs/proj63/PriChain对照与指标核验.md')
docset.extend([base/'log/README.md',base/'tests/cooperation/README.md', base/'tests/cooperation/cancel/README.md', base/'log/cooperation-cancel-v2/README.md'])
# The current index also links to source and demonstration archives.
docset.extend(base/'docs'/name for name in (
    'README.md', 'README.en.md', 'faq.md', 'openharmony.md',
    '源码与文档对应关系.md', 'upstream/项目文档.md', 'upstream/开发设计文档.md',
    '原生锁时延原表.md', 'AI辅助开发记录.md', '社区投稿.md', '历史报告路径.md'))
docset.append(base/'tests/lockcoop/openharmony-rk3568/README.md')
# Include both active studies and the withdrawn documents that explain the stop.
study=[base/name for name in ('docs/proj63/kernadapt-cooperation',
                              'evidence/proj63/2026-12-18-kernadapt-cooperation',
                              'tests/proj63/kernadapt-cooperation')]
if (base/'README.en.md').is_file():
    docset.append(base/'README.en.md')
archive = base / 'docs/archive'
for section in ('proj63/development', 'upstream'):
    if not (archive / section / 'README.md').is_file():
        raise SystemExit(f'missing archive index: {section}')
docset.extend(sorted(archive.rglob('*.md')))
if (base/'CONTRIBUTING.md').is_file():
    docset.append(base/'CONTRIBUTING.md')
for folder in study:
    docset.extend(sorted(folder.rglob('*.md')))

def anchored(target, fragment):
    if not target.is_file():
        return False
    body=target.read_text(encoding='utf-8')
    match=re.fullmatch(r'L(\d+)(?:-L(\d+))?',fragment)
    if match:
        first,last=match.groups()
        return 1<=int(first)<=int(last or first)<=len(body.splitlines())
    # The study uses explicit HTML ids and simple unformatted heading links.
    if f'id="{fragment}"' in body:
        return True
    names=re.findall(r'^#{1,6} +(.+)$',body,re.M)
    return any(name.lower().replace(' ','-')==fragment for name in names)

count=0
errors=[]
for path in docset:
    if path.name == "proj63-Linux锁优先级传递.md":
        page=path.read_text(encoding='utf-8')
        anchors=re.findall(r'<a id="(sec\d+)"></a>', page)
        sections=re.findall(r'\]\(#(sec\d+)\)', page)
        if anchors!=sections or anchors!=[f"sec{x:02}" for x in range(2,20)]:
            errors.append((path.name,"design TOC / section IDs"))
    source=path.read_text(encoding='utf-8')
    links=re.findall(r'\]\(([^)\s]+)\)',source)
    if path.parent==base:
        links.extend(re.findall(r'<(?:a|img)\b[^>]*?(?:href|src)="([^"]+)"',source))
    for link in links:
        if '://' in link or link.startswith('mailto:'):continue
        location,_,fragment=unquote(link).partition('#')
        q=(path.parent/location).resolve() if location else path
        strict=path.parent==base or any(path.is_relative_to(d) for d in study)
        if (not q.is_relative_to(base) or not q.exists() or
                (strict and fragment and not anchored(q,fragment))):
            errors.append((str(path.relative_to(base)),link))
        count+=1
if errors: raise SystemExit(f'broken local links: {errors}')
print('navigation:',len(docset),'documents,',count,'local links')
