#!/usr/bin/env python3
"""Offline rebuild of the supplement tables from archived derived inputs."""
import argparse
import csv
import hashlib
import io
import json
import lzma
from pathlib import Path
from statistics import median


ROOT = Path(__file__).resolve().parent
R = ROOT / 'results'
sources = {}
inputs = {}
outputs = {}


def read(p):
    val = inputs[p].encode('utf-8')
    sources[p] = hashlib.sha256(val).hexdigest()
    return val


def get(p):
    return json.loads(read(p))


def need(x, why):
    if not x:
        raise ValueError(why)


def pick(seq, **ids):
    selected = [d for d in seq if all(d[k] == v for k, v in ids.items())]
    need(len(selected) == 1, ids)
    return selected[0]


def out(p, rows):
    text = io.StringIO(newline='')
    csv.writer(text).writerows(rows)
    outputs[p] = text.getvalue().encode('utf-8-sig')


def read_core():
    global g,h,s,a,v
    g=get('group/group.json')
    h=get('latency/latency.json')
    s=get('spin/spin.json')['summary']
    a=get('off/static.json')
    v=get('versions.json')
    delivery=get('delivery.json')
    need(delivery['tested_inputs']==99 and all(p.endswith('README.md') for p in delivery['stage_differences']),'delivery')
    need(all(a[b]['asm_equal']==a[b]['n']==15 and a[b]['byte_equal']==12 for b in ['historical','current']),'object mismatch')
    need(a['current']['command_equal']==15 and a['current_config']['effective_equal'] and a['current_config']['no_optional_objects'],'inputs')
    need(a['behavior']['records']==43 and a['behavior']['byte_equal'] and a['linked']['same_code_and_address'] and a['structure_sizes_equal'],'off')
    need(all(a['builds'][k]['matching_candidate_files']==44 for k in ['OFF','GROUP','Boff','Boffq','Bspin','Bcost','Bfair','Bshort']),'candidate')
    need(len(v['seven_deliveries'])==7 and len(v['matching_git_trees'])==5,'source history')
    for d in h['formal']:
        need(d['status']=='HOLD' and d['images']['G']==a['builds']['GROUP']['sha256_image'] and d['images']['Q']==a['builds']['Q']['sha256_image'],'fixed Q/G images')
    for k,z,w in [('RC1',204,84),('B',0,0)]:
        x=pick(g['overall'],version=k,arm='GROUP')
        need([x[t] for t in ['reader_zero','reader_records','any_zero_reader_windows','windows','writer_zero','writer_records']]==[z,1236,w,384,0,1152],k)
        for interface,n in [('Q',1),('GROUP',8)]:
            r=pick(g['coverage'],version=k,arm=interface,readers=8)
            need(r['max_at_target']==r['min_at_target']==n,k)
    need(sum(x.get('grants',0) for x in s)==4864 and sum(x.get('head_on_17',0) for x in s)==256,'bypass')
    for k,c in [('spin0',9),('Bspin',0)]:
        x=pick(s,batch=k,arm='spin')
        need(x['n']==96 and x['zeros']==c,k)
    for scene,expected in [(12,[-52.23,-47.87,-50.93,-62.72]),(20,[-49.17,-49.54,-49.61,-49.35])]:
        r=[d for d in h['latency'] if d['scene']==scene]
        need([round(100*(d['G_p99_ns']/d['Q_p99_ns']-1),2) for d in r]==expected and not any(d['all_arms_pass'] for d in r),scene)

def high_only():
    rows=list(csv.DictReader(read('group/windows.csv').decode('utf-8-sig').splitlines()))
    ans=[]
    for ver in ('RC1','A','B'):
        paired={}
        for arm in ['Q','GROUP']:
            sample=[r for r in rows if r['version']==ver and r['arm']==arm and int(r['scene']) not in (0,2)]
            paired[arm]={(r['batch'],r['block'],r['scene']):int(r['W0_p99_ns']) for r in sample}
            need(len(paired[arm])==len(sample)==336,'mixed priority pairs')
        x,y=paired.values()
        need(x.keys()==y.keys(),'unpaired W0')
        ans.append(dict(version=ver,fifo='60/50/40',pairs=len(x),Q_median_ns=median(x.values()),GROUP_median_ns=median(y.values()),
            paired_pct=100*(median(y[k]/x[k] for k in x)-1),higher=sum(y[k]>x[k] for k in x)))
    return ans

def collect_tables(four,primary,writer,high):
    totals=[['数据批次','构建或提交','场景/协议','接口','指标','数值','单位','样本与统计方法','证据级别','复核输入（相对 results）']]
    fair=[['批次','构建或提交','场景','接口','读者数','W0/W1/W2 FIFO','写间隔下限 μs','加长读者','窗口数','名义秒数','读者记录数','读者零服务','写者记录数','写者零服务','有读者零服务窗口','全部读者零服务窗口','读成功','写成功','最长读等待 ns','最长写等待 ns','W0 窗口P99中位数 ns','写者最少次数逐窗中位数','读写总成功每秒','截止未完成读请求','证据文件']]
    def put(name,build,scene,arm,k,val,unit,how,level,source):
        totals.append([name,build,scene,arm,k,val,unit,how,level,source])
    for pack,pre,src in [(g,'历史压力','group/group.json'),(four,'补测四读','four/four.json')]:
        for d in pack['overall']+pack['scenes']:
            nm=pre+' '+d['version']
            bd=({'RC1':'342c4b3','A':'88cb4a8','B':'9e57df6'} if pack is g else {'R':'f20e601 RC1','B':'f20e601 增强'})[d['version']]
            sc=d.get('scene','all')
            arm='GROUP' if d['arm'] in ('G','GROUP') else 'Q 接口'
            fair.append([nm,bd,sc,arm,*[d.get(k,'') for k in ('readers','writer_fifo','pause_us','long_reader','windows','seconds','reader_records','reader_zero','writer_records','writer_zero','any_zero_reader_windows','all_zero_reader_windows','reader_total','writer_total','reader_max_wait_ns','writer_max_wait_ns','W0_p99_ns_window_median','least_writer_success_window_median','total_per_second','reader_pending')],src])
            if sc!='all':continue
            for k,label,how,unit in [
                ('reader_zero','读者零服务',str(d['reader_records'])+' 条读者记录','条'),('writer_zero','写者零服务',str(d['writer_records'])+' 条写者记录','条'),
                ('any_zero_reader_windows','存在读者零服务的窗口',str(d['windows'])+' 个窗口','窗'),
                ('reader_max_wait_ns','最长读等待','含越过截止点的请求','ns'),('writer_max_wait_ns','最长写等待','含越过截止点的请求','ns'),
                ('reader_total','读获锁','窗内成功合计','次'),('writer_total','写获锁','窗内成功合计','次'),
                ('r8_median','八读者每人每窗成功次数','576 条的中位数','次'),('least_writer_success_window_median','每窗末位写者服务次数','各窗口三人最小值的中位数','次'),
                ('W0_p99_ns_window_median','W0 等待 P99','各窗 P99 的中位数','ns'),
                ('total_per_second','读写获锁速率','总成功次数 / '+str(d['seconds'])+' s 名义窗口','次/s')]:
                if k in d:put(nm,bd,'全场景',arm,label,d[k],unit,how,'窗口观测',src)
            if pack is g:
                z=pick(high,version=d['version'])
                put(nm,bd,'混合 FIFO 60/50/40',arm,'最高优先级写者等待 P99',z[d['arm']+'_median_ns'],'ns','336 个窗口 P99 的中位数','窗口观测','group/windows.csv')
                if d['version']!='A':
                    z=pick(g['coverage'],version=d['version'],arm=d['arm'],readers=8)
                    put('定向调试 '+d['version'],bd,'八读者',arm,'同时达到目标优先级',z['min_at_target'],'人',str(z['active_snapshots'])+' 次有源快照，分母 8','功能','group/group.json')
    for d in s:
        batch=d['batch']
        b='342c4b3' if batch in ('cost','handoff') else '6b7b36f' if batch=='spin0' else 'fd3fc96' if batch.startswith('bound') else '9e57df6'
        arm='原生 rwlock_t' if d['arm']=='native' else '增强 SPIN' if b in ('9e57df6','fd3fc96') else '旧 SPIN' if b=='6b7b36f' else 'RC1 SPIN'
        for k,lab,unit,how in [('read_ns','读锁对','ns/对','每批 8192 对的均值'),('write_ns','写锁对','ns/对','每批 8192 对的均值'),
            ('high_first','指定高优写者先获','轮','6×256 轮合计'),('high_p50_ns','高优写者 P50','ns','每启动 256 轮'),('high_p99_ns','高优写者 P99','ns','每启动 256 轮'),
            ('all_p50_ns','全部释放 P50','ns','每启动 256 轮'),('all_p99_ns','全部释放 P99','ns','每启动 256 轮'),
            ('zeros','参与者零服务','条','96 条记录'),('minimum','最少服务次数','次','96 条记录最小值'),('W0_median','低优 W0 成功','次','连续写 12 窗中位数'),
            ('R0_median','低优 R0 成功','次','连续写 12 窗中位数'),('W2_median','高优 W2 成功','次','连续写 12 窗中位数'),
            ('grants','授予顺序核对','次','128×19 次'),('head_on_17','第 17 次交给队首','轮','128 轮')]:
            if k in d:put('SPIN '+batch,b,batch,arm,lab,d[k],unit,how+('，批内统计后取六启动中位数' if k.endswith('_ns') else ''),'功能' if batch.startswith('bound') else '受控观测','spin/spin.json')
    for key,data in [('冷启动长测',primary),('独立写者短测',writer)]:
        pre='primary' if data is primary else 'writer'
        for d in data['intervals']:
            metric=d['metric']
            how='各启动统计值的中位数，'+str(len(d['values']))+' 次启动'
            if key=='独立写者短测' and 'cpu' in metric:how+='，CPU 取批均值中位数'
            lab,unit={'p50_ns':('等待 P50','ns'),'p95_ns':('等待 P95','ns'),'p99_ns':('等待 P99','ns'),'writer_cpu_ns':('写者 CPU','ns/次'),
                'ns_per_pair':('无竞争锁对开销','ns/对'),'pairs_per_s':('无竞争吞吐','对/s'),'cpu_ns':('无竞争任务 CPU','ns/对')}[metric]
            arm={'RC':'RC1 GROUP','GROUP':'增强 GROUP','Q':'Q','OFF':'Q-OFF'}[d['arm']]
            put(key,'f20e601',d['scene'],arm,lab,d['median'],unit,how,'探索性，单元'+('通过筛查' if d['screen'] else '未通过筛查'),'off/'+pre+'.json')
    for d in primary['invalid']:
        z=d.get('guest_only',{})
        for cell in z.get('cells',[]):
            for k in ('p50_ns','p95_ns','p99_ns'):
                put('长测失败启动','f20e601',cell['id'],d['key'],k,cell[k],'ns',d['filename'],'宿主守护失败，仅保留原值','off/primary.json')
        for item in z.get('throughput',[]):
            put('长测失败启动','f20e601',str(item['family'])+'-'+str(item['read']),d['key'],'原始吞吐',item['ops_per_sec'],'对/s',d['filename']+' 第 '+str(item['rep'])+' 批','宿主守护失败，仅保留原值','off/primary.json')
    for d in writer['invalid']:
        for z in d['guest_only']['donation_handoff']:
            for k in ('wait_p50_ns','wait_p95_ns','wait_p99_ns','writer_cpu'):
                val=z[k] if k!='writer_cpu' else z[k]['median_batch_ns']
                put('写者短测失败启动','f20e601',str(z['readers'])+'x'+str(z['steps']),d['key'],k,val,'ns',d['filename'],'宿主守护失败，仅保留原值','off/writer.json')
    for kind in ['latency','throughput']:
        for d in h[kind]:
            for arm in ('N','Q','G'):
                for k,label in ([('p50_ns','等待 P50'),('p99_ns','等待 P99')] if kind=='latency' else [('ops_s','无竞争吞吐')]):
                    put(d['batch']+' '+d['order'],pick(h['formal'],batch=d['batch'])['freeze'][:7],d.get('scene',d.get('op')),arm,label,d[arm+'_'+k],
                    'ns' if kind=='latency' else '对/s','每格 1024 个样本' if kind=='latency' else '三批速率的中位数','HOLD','latency/latency.json')
    for d in h['short']:
        for arm in ('Q','G'):
            for k,label in [('p50_ns','等待 P50'),('p99_ns','等待 P99'),('writer_cpu_ns','写者 CPU')]:
                put(d['batch'],d['freeze'],f"{d['readers']}x{d['steps']}",arm,label,d[arm+'_'+k],'ns','每启动 192 次，六启动中位数','探索性','latency/latency.json')
    for d in h['solo']:
        for arm in ('Q','G'):
            for k,label in [('wall_ns','无竞争锁对开销'),('cpu_ns','无竞争任务 CPU')]:
                put(d['batch'],d['freeze'],d['op'],arm,label,d[arm+'_'+k],'ns/对','每批 4096 对，六启动中位数','探索性','latency/latency.json')
    out('综合性能对照.csv',totals)
    out('公平性对照.csv',fair)
    return {'performance_rows':len(totals)-1,'pressure_rows':len(fair)-1}

def audit(data):
    ans={}
    for label,m in [('wait','p99_ns'),('solo','pairs_per_s')]:
        def selected(d):return d['test']==label and d['metric']==m
        cells=[d for d in data['intervals'] if selected(d)]
        scores={k:sum(d['screen'] and d['arm']==k for d in cells) for k in ['Q','OFF','RC','GROUP']}
        vs=[d for d in data['comparisons'] if selected(d) and d['candidate']=='OFF' and d['baseline']=='Q']
        ans[label]=dict(pass_by_arm=scores,total_per_arm=len(vs),Q_OFF_both=sum(x['both_screen'] for x in vs),Q_OFF=vs)
    return ans

def check_static():
    behavior = a['behavior']
    need(sum(behavior[k] for k in ('census', 'cancellations', 'completion')) == 43, 'rollback')
    for kind, config in [('historical', 'older_config'), ('current', 'current_config')]:
        records = a[kind]['objects']
        need(len(records) == len({r['object'] for r in records}) == 15, kind)
        need(all(r['disassembly_equal'] and r['executable_equal'] for r in records), kind)
        need(sum(r['left_sha256'] == r['right_sha256'] for r in records) == 12, kind)
        need(sum(r['code_bytes'] for r in records) == a[kind]['sum_text_bytes'] == 131967, kind)
        cfg = a[config]
        need(cfg['settings'] == 686 and cfg['effective_equal'] and not cfg['bzImage_equal'], config)
    sections = [r for r in a['linked']['sections'] if r['exec']]
    need(len(sections) == a['linked']['code_sections'] == 5, 'executable sections')
    need(sum(r['size_Q'] for r in sections) == a['linked']['code_bytes'] == 4543064, 'code size')
    need(all(r['same_address'] and r['size_Q'] == r['size_OFF'] and
             r['sha256_Q'] == r['sha256_OFF'] for r in sections), 'linked code')
    sizes = a['builds']['Q']['sizes']
    need(sizes == a['builds']['OFF']['sizes'] and len(sizes) == 8, 'type sizes')
    print('Q/OFF: 43 records, 686 settings, 2 x 15/15 disassemblies, '
          '8 sizes, 5 sections / 4543064 bytes. Images differ.')


def check_windows():
    rows = list(csv.DictReader(read('group/windows.csv').decode('utf-8-sig').splitlines()))
    need(len(rows) == 2304, 'windows')
    for version in ('RC1', 'A', 'B'):
        paired = {}
        for arm in ('Q', 'GROUP'):
            sample = [r for r in rows if r['version'] == version and r['arm'] == arm]
            paired[arm] = {(r['batch'], r['block'], r['scene']): r for r in sample}
            need(len(paired[arm]) == len(sample) == 384, (version, arm))
            result = pick(g['overall'], version=version, arm=arm)
            need(sum(int(r['reader_zero']) for r in sample) == result['reader_zero'], 'reader zeros')
            if arm == 'Q':
                need(result['reader_records'] == 1236 and result['reader_zero'] == 0, version)
            for r in sample:
                counts = [int(r[f'W{i}_success']) for i in range(3)]
                need(min(counts) == int(r['least_writer_success']) > 0, 'writer minimum')
        q, group = paired['Q'], paired['GROUP']
        need(q.keys() == group.keys(), 'Q/G pairing')
        if version == 'B':
            paired_stats = pick(g['paired'], version='B', scene='all')
            for key in ('least_writer_success', 'W2_success'):
                change = 100 * (median(int(group[k][key])/int(q[k][key]) for k in q) - 1)
                need(round(change, 4) == paired_stats[key + '_change_pct'], key)
                print(f'B vs paired Q: {key} {change:+.4f}%')
    print('RC1, A, B: same-batch Q zero service 0/1236 readers, 0/1152 writers each')


def repeat(values):
    return 100 * (max(values)/min(values) - 1)


def check_histories():
    for gate in h['formal']:
        batch = gate['batch']
        for name, metrics in [('direct', ('p50_ns', 'p99_ns')), ('throughput', ('ops_s',))]:
            rows = [r for r in h[name + '_repeat'] if r['batch'] == batch]
            results = []
            for r in rows:
                gaps = [repeat([r['fwd_' + metric], r['rev_' + metric]]) for metric in metrics]
                ok = r['clock_pass'] and max(gaps) <= 5
                need(ok == r['passed'], (batch, name))
                results.append(ok)
            need(sum(results) == gate[name]['total_pass'] and len(rows) == gate[name]['total'], batch)
        for scene in (12, 20):
            cells = [pick(h['latency'], batch=batch, order=order, scene=scene) for order in ('NQG', 'GQN')]
            variations = [round(100 * (r['G_p99_ns']/r['Q_p99_ns'] - 1), 2) for r in cells]
            print(f'Historical {batch} scene {scene} P99 % NQG/GQN: {variations}')


def check_new(primary, writer, four):
    for dataset, passed in ((primary, 7), (writer, 13), (four, 6)):
        need(dataset['status'] == 'HOLD' and len(dataset['boots']) == passed, 'online results')
        slots = {r['index']:r['key'] for r in dataset['boots']}
        slots.update({r['boot']:r['key'] for r in dataset['invalid']})
        need([slots[i+1] for i in range(len(dataset['order']))] == dataset['order'], 'boot order')
    need(all('No module named' in r['reason'] for r in four['invalid']), 'parser failures')
    print('32 boots: 26 online, 4 guard failures, 2 parser failures retained')
    for test, fields, target in [('wait', ('p50_ns', 'p99_ns'), (1, 7)),
                                 ('solo', ('pairs_per_s',), (4, 5))]:
        rows = primary['waits' if test == 'wait' else 'solo']
        scenes = sorted({r['scene'] for r in rows})
        shared = []
        for scene in scenes:
            ok = []
            for arm in ('Q', 'OFF'):
                sample = [pick(rows, scene=scene, key=arm, block=i) for i in (1, 2)]
                within = all(repeat([r[k] for r in sample]) <= 5 for k in fields)
                passed = within and all(r['clock'] for r in sample)
                cell = pick(primary['intervals'], arm=arm, scene=scene, test=test, metric=fields[-1])
                need(passed == cell['screen'], (scene, arm))
                ok.append(passed)
            if all(ok):
                shared.append(scene)
        need((len(shared), len(scenes)) == target, test)
        print(f'Q/OFF 5% screen: {test} {len(shared)}/{len(scenes)}')
    for scene, expected in [('12', [-45.78, -44.97]), ('20', [-55.28, -46.36])]:
        values = []
        for block in (1, 2):
            q, group = [pick(primary['waits'], key=k, block=block, scene=scene)['p99_ns']
                        for k in ('Q', 'GROUP')]
            values.append(round(100 * (group/q - 1), 2))
        need(values == expected, scene)
        print(f'New GROUP/Q scene {scene} P99 % forward/reverse: {values}')


def run():
    read_core()
    primary=get('off/primary.json')
    writer=get('off/writer.json')
    fourruns=get('off/four.json')
    four=get('four/four.json')
    for d,n in [(primary,8),(writer,16),(fourruns,8)]:
        need(d['repeat_percent']==5 and len(d['boots'])+len(d['invalid'])==n,'incomplete experiment, retain every attempt')
    need([(x['boot'],x['key'],x['reason']) for x in primary['invalid']]==[(6,'RC','RuntimeError: lost vCPU thread')],'review guard status')
    need([(x['boot'],x['key']) for x in writer['invalid']]==[(6,'RC'),(8,'Q'),(15,'Q')],'review writer diagnostic')
    need(all(x['guest_only']['status']=='PASS' and x['reason']=='RuntimeError: lost vCPU thread' for x in writer['invalid']),'writer guard')
    need([x['boot'] for x in fourruns['invalid']]==[1,2] and all(x['offline_parser_only'] for x in fourruns['invalid']),'review four reader diagnostics')
    boots=[x for d in (primary,writer,fourruns) for x in sorted(d['boots']+d['invalid'],key=lambda k:k['start'])]
    need(all(p['end']<q['start'] for p,q in zip(boots,boots[1:])),'overlapping VM intervals')
    need(len(set(b['log_sha256'] for b in boots))==32,'duplicate log')
    need(len(primary['waits'])==49 and len(writer['waits'])==78 and len(four['windows'])==32,'record counts')
    check_static()
    check_windows()
    check_histories()
    check_new(primary, writer, fourruns)
    high=high_only()
    counts=collect_tables(four,primary,writer,high)
    report=dict(default='Q',admission='HOLD',repeat_percent=5,
        rule='组内 100 × (最大值 / 最小值 − 1)。正式协议全部单元均须通过原时钟、结构与重复性检查。补测仅作诊断。',
        comparison='同批同负载、同区组逐对计算 100 × (候选 / 基线 − 1)，再取中位数。无竞争吞吐按锁操作对计。正反顺序不混池。',
        source_files_sha256=sources,rows=counts,revision=v['remote_ref_at_start'],delivery_sources=v['verified_patches'],
        static=dict(behavior=a['behavior'],new_config=a['current_config'],sizes=a['builds']['Q']['sizes'],linked_exec_bytes=a['linked']['code_bytes'],
             executable_match=a['linked']['same_code_and_address'],changed_sections=a['linked']['changed'],
             objects={k:{m:n for m,n in a[k].items() if m!='objects'} for k in ['historical','current']}),
        pressure=dict(group=g['overall'],mixed_high=high,coverage=[d for d in g['coverage'] if d['readers'] in (4,8)],paired_B=[d for d in g['paired'] if d['version']=='B']),
        historical=dict(gates=h['formal'],dual=[d for d in h['latency'] if d['scene'] in (12,20)],excluded=h['excluded']),
        fresh=dict(attempts=len(boots),invalid={k:[{a:z for a,z in x.items() if a!='guest_only'} for x in v['invalid']] for k,v in [('primary',primary),('writer',writer),('four',fourruns)]},online_passes=sum(len(d['boots']) for d in (primary,writer,fourruns)),all_serialized=True,measured_long=sum(r['n'] for r in primary['waits']),measured_writer=sum(r['n'] for r in writer['waits']),
            primary=audit(primary),writer=audit(writer),four=four['overall'],four_pairs=four['paired']),spin=s)
    outputs['summary.json'] = (json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)+'\n').encode()
    need(set(sources) == set(inputs), 'unused inputs')
    for key, raw in outputs.items():
        need((R/key).read_bytes() == raw, 'rebuild mismatch: ' + key)
    print('Rebuilt tables and summary match:', counts, 'admission:', report['admission'])


def verify(export=None):
    for line in (ROOT/'SHA256SUMS').read_text(encoding='utf-8').splitlines():
        expected, name = line.split('  ', 1)
        need(hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == expected, name)
    inputs.update(json.loads(lzma.decompress((ROOT/'inputs.json.xz').read_bytes())))
    run()
    if export is not None:
        export.mkdir(exist_ok=False)
        for name, raw in [(k, v.encode('utf-8')) for k, v in inputs.items()] + list(outputs.items()):
            path = export / 'results' / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(raw)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--export', type=Path, help='write inputs and reconstructed results to a new directory')
    verify(parser.parse_args().export)
