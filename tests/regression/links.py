"""Check the published documentation, team record and links from the checkout."""
import csv
import html
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

base = Path(__file__).resolve().parents[2]
design = base / 'docs/archive/proj63-Linux锁优先级传递.md'
report = base / 'docs/KernAdapt-PI-技术报告.md'
team = base / 'docs/AI辅助开发说明.md'
study = base / 'docs/proj63/stage3'
required = [
    design, report, team, study / 'final.md', study / 'callsites.md',
    *[base / name for name in (
        'README.md', 'docs/CHANGELOG.md', 'docs/CONTRIBUTING.md', 'docs/NOTICE.md', 'docs/ATTRIBUTION-PROJ63.md', 'tests/README.md',
        'tests/lockcoop/openharmony-rk3568/README.md', 'evidence/log/README.md',
        'evidence/log/cooperation-cancel-v2/README.md', 'tests/cooperation/README.md',
        'tests/cooperation/cancel/README.md', 'tests/proj63/stage3/README.md',
        'docs/proj63/JUDGE_QUICKSTART.zh.md', 'docs/proj63/P0.md',
        'docs/proj63/PriChain对照与指标核验.md', 'docs/archive/upstream/README.md',
        'docs/proj63/kernadapt-cooperation/README.md', 'docs/README.md',
        'docs/README.en.md', 'docs/faq.md', 'docs/openharmony.md',
        'docs/源码与文档对应关系.md', 'docs/upstream/项目文档.md',
        'docs/upstream/开发设计文档.md', 'docs/原生锁时延原表.md', 'docs/社区投稿.md',
        'docs/原作与本届增量说明.md', 'docs/第三方来源与许可证.md', 'docs/测试与验收说明.md',
        'docs/已知问题与适用范围.md', 'docs/环境配置与复现.md', 'docs/第三方依赖与工具说明.md',
    )],
]
# The README lists the complete top level of the published checkout.
readme = (base / 'README.md').read_text(encoding='utf-8')
tree = readme.split('## 仓库目录', 1)[1].split('```text', 1)[1].split('```', 1)[0]
listed = re.findall(r'^[├└]── (\S+)', tree, re.M)
manifest = base / 'docs/compact.sha256'
root_files = {'.gitattributes', 'LICENSE', 'Makefile', 'README.md'}
folders = ('docs', 'envr', 'evidence', 'kernel', 'scripts', 'src', 'tests')
expected = root_files | {folder + '/' for folder in folders}
snapshot = set()
for line in manifest.read_text(encoding='utf-8').splitlines():
    first, sep, _ = line.split('  ', 1)[1].partition('/')
    snapshot.add(first + sep)
    if not sep and not (base / first).is_file():
        raise SystemExit(f'missing root file from snapshot: {first}')
if snapshot != expected:
    raise SystemExit(f'unexpected snapshot layout: {sorted(snapshot ^ expected)}')
if len(listed) != len(expected) or set(listed) != expected:
    raise SystemExit('README directory overview differs from snapshot contents')
if f']({report.relative_to(base).as_posix()})' not in readme:
    raise SystemExit('missing README link to the technical report')
for path in required:
    if not path.is_file():
        raise SystemExit(f'missing documentation: {path.relative_to(base)}')

# Only Git's explicit skip-worktree entries can be absent in a sparse checkout.
sparse = set()
if (base / '.git').exists():
    tracked = subprocess.check_output(['git', 'ls-files', '-t', '-z'], cwd=base)
    top = set()
    for item in tracked.split(b'\0'):
        if item:
            first, sep, _ = item[2:].decode().partition('/')
            top.add(first + sep)
    if top != expected:
        raise SystemExit(f'unexpected tracked top-level entries: {sorted(top ^ expected)}')
    sparse = {item[2:].decode() for item in tracked.split(b'\0') if item.startswith(b'S ')}

docset = set(base.glob('*.md'))
for folder in folders:
    docset.update((base / folder).rglob('*.md'))
docset = sorted(path for path in docset if path.is_file())
attribution = 'LockCoop、LockBoost、LockNest 和控制面源自 KernAdapt-PI 团队原作。'
# The README links directly to the module history and notice instead of repeating them.
for source_page in ('docs/原作与本届增量说明.md', 'docs/NOTICE.md'):
    if not re.search(r'(?<!!)\[[^\]\n]+\]\(' + re.escape(source_page) + r'\)', readme):
        raise SystemExit(f'missing README attribution link: {source_page}')
for page in (design, report, team, base/'docs/NOTICE.md', base/'docs/ATTRIBUTION-PROJ63.md',
             base/'docs/原作与本届增量说明.md', base/'docs/scheduler/README.md',
             base/'docs/proj63/kernadapt-cooperation/architecture.md', base/'docs/CITATION.cff'):
    if page.read_text(encoding='utf-8').count(attribution) != 1:
        raise SystemExit(f'inconsistent module attribution: {page.relative_to(base)}')

record = team.read_text(encoding='utf-8')
papers = [doc.read_text(encoding='utf-8') for doc in (design, report)]
for i, name in enumerate(('周璟逸', '李睿林', '程杨旭辉')):
    first, last = 8*i+1, 8*i+8
    row = re.findall(rf'^\| {name} \| {first:02}–{last:02} \| ([^|\n]+) \| 已确认 \|$', record, re.M)
    if len(row) != 1 or any(paper.count(f'| {name} | {row[0]} |') != 1 for paper in papers):
        raise SystemExit(f'inconsistent team record: {name}')
    section = record.split('### ' + name + ' · ', 1)[-1].split('\n### ', 1)[0]
    if re.findall(r'^\| (\d{2})　', section, re.M) != [f'{k:02}' for k in range(first, last+1)]:
        raise SystemExit(f'incomplete module list: {name}')
if record.count('## AI 辅助开发\n') != 1 or '直接编写或修改' not in record:
    raise SystemExit('missing implementation disclosure')

with (study / 'callsites.tsv').open(encoding='utf-8', newline='') as f:
    rows = list(csv.DictReader(f, delimiter='\t'))
if (len(rows) != 199 or len({(r['file'], r['line']) for r in rows}) != 199
        or any(r['team_scope_confirmation'] != '已确认' or
               r['source_check'] != '两树逐行比对一致' for r in rows)):
    raise SystemExit('inconsistent call site coverage')

def heading_id(name):
    """Slug for the simple Markdown headings used in this project."""
    name = re.sub(r'<[^>]*>', '', name.strip().lower())
    name = re.sub(r'\[([^]]+)\]\([^)]+\)', r'\1', name)
    return re.sub(r'[^\w\- ]', '', html.unescape(name)).replace(' ', '-')


def check_report_toc(source):
    # GitLab strips hand-written HTML IDs. Require links to the actual headings
    # in section 1, without counting cross-references elsewhere in the report.
    headings = list(re.finditer(r'^## +(.+)$', source, re.M))
    if (len(headings) != 19 or headings[0][1] != '1. 目录' or
            any(not re.fullmatch(rf'{n}\. +\S.*', h[1]) for n, h in enumerate(headings, 1))):
        raise SystemExit('technical report needs sections 1 through 19 in order')
    toc = source[headings[0].end():headings[1].start()]
    targets = [unquote(s) for s in re.findall(r'\]\(#([^)\s]+)\)', toc)]
    expected = [heading_id(h[1]) for h in headings[1:]]
    if targets != expected:
        raise SystemExit('technical report TOC must link to headings 2 through 19 in order')


def anchored(target, fragment):
    if target.suffix.lower() == ".pdf" and re.fullmatch(r"page=[1-9][0-9]*", fragment):
        return target.is_file()
    if not target.is_file():
        return False
    body=target.read_text(encoding='utf-8')
    match=re.fullmatch(r'L(\d+)(?:-L?(\d+))?',fragment)
    if match:
        first,last=match.groups()
        return 1<=int(first)<=int(last or first)<=len(body.splitlines())
    # The study uses explicit HTML ids and simple unformatted heading links.
    if target != report and f'id="{fragment}"' in body:
        return True
    names=re.findall(r'^#{1,6} +(.+)$',body,re.M)
    return any(heading_id(name) == fragment for name in names)

count=0
errors=[]
for path in docset:
    source=path.read_text(encoding='utf-8')
    if path == report:
        check_report_toc(source)
    elif path == design:
        # The archived design keeps its original anchors for offline replay.
        anchors=re.findall(r'<a id="(sec\d+)"></a>', source)
        sections=re.findall(r'\]\(#(sec\d+)\)', source)
        if anchors!=sections or anchors!=[f"sec{x:02}" for x in range(2,20)]:
            errors.append((path.name,"design TOC / section IDs"))
    links=re.findall(r'\]\(([^)\s]+)\)',source)
    links.extend(re.findall(r'<(?:a|img)\b[^>]*?(?:href|src)="([^"]+)"',source))
    for link in links:
        if '://' in link or link.startswith('mailto:'):continue
        location,_,fragment=unquote(link).partition('#')
        q=(path.parent/location).resolve() if location else path
        if (not q.is_relative_to(base) or not q.exists() or
                (fragment and not anchored(q,fragment))):
            if not q.exists() and q.is_relative_to(base) and q.relative_to(base).as_posix() in sparse:
                continue
            errors.append((str(path.relative_to(base)),link))
        count+=1
if errors: raise SystemExit(f'broken local links: {errors}')
print('navigation:',len(docset),'documents,',count,'local links')
