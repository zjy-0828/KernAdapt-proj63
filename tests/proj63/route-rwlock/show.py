"""Show one unpooled latency and window-fairness report from a validated replay."""
import argparse,csv
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('parsed',type=Path);a=p.parse_args()
def data(name):return list(csv.DictReader((a.parsed/name).open()))
by={(r['case'],r['scope'],r['metric'],r['arm']):float(r['median']) for r in data('by-arm.csv')}
effect={(r['case'],r['scope'],r['metric']):r for r in data('contrasts.csv') if r['from_arm']=='native' and r['to_arm']=='on'}
def line(c,s,k,desc,d=1):
    vals=[by[c,s,k,arm]/d for arm in ('native','off','on')];e=effect[c,s,k]
    change=f"{float(e['paired_pct_median']):+.2f}%" if e['paired_pct_median'] else 'undefined'
    print(f'{desc:48} {vals[0]:>12,.3f} {vals[1]:>12,.3f} {vals[2]:>12,.3f} {change:>12}')
if (a.parsed/'adapter_counts.csv').is_file():
    flags=[r for r in data('adapter_counts.csv') if int(r['lost']) or int(r['failed'])]
    if flags:
        print('Strict observer check failed in '+', '.join(f"{r['boot']} (lost={r['lost']}, failed={r['failed']})" for r in flags)+'. Every timed boot is included here.')
        print('Clean paired-block sensitivity is provided separately.')
print('Guest HPET, cold-boot medians; paired change calculated within each complete block.')
print(f'{"fixed workload":48} {"direct":>12} {"typed-off":>12} {"typed-on":>12} {"on/direct":>12}')
for access in ('read','write'):line('solo',access,'operations_per_second','solo '+access+' pairs/s')
for p in ('p50','p95','p99','max'):line('latency','writer',p+'_wait_ns','two reader holds, high writer '+p+' (us)',1e3)
for k in ('mid_before_r0_pre','mid_during_r0_unlock_call','mid_after_r0_unlock_return'):line('latency','writer',k,k+' (of 1024)')
for c in ('equal','mixed','equal_paced','mixed_paced'):
    print('\n'+c+'  [250 ms common window]')
    for k,label,d in [('operations_per_second','completed writer sections/s',1),('jain_writer_admissions','Jain of 3 writer admission counts',1),('zero_service_writers','writers with zero admission',1),('max_writer_gap_ns','longest in-window completion gap, any W (ms)',1e6),('writers_waiting_at_cut','writers pending admission at cutoff',1)]:line(c,'all_writers',k,label,d)
    for r in ('R0','R1'):line(c,r,'acquisitions_by_cut',r+' post-start read admissions',1)
print('\nPublic request to return; acquisition by cutoff and cleanup after cutoff are distinct.')
print('Equal and mixed priorities, paced and saturated producers have different offered loads.')
print('The typed --thread-rwlock-pi probes are opt-in. Stats-only still runs their hot-path hooks.')
if (a.parsed/'ablation-paired.csv').is_file():
    changes=data('ablation-paired.csv')
    print('\nAdditional cold boots: paired solo throughput changes, block 1 / block 2.')
    for old,op,new,np in [('native','off','off','off'),('off','off','on','off'),('native','off','native','on'),('off','off','off','on'),('on','off','on','on')]:
        results=[]
        for k in ('read','write'):
            results.append(' / '.join(f"{float(r['delta_pct']):+.1f}%" for r in sorted(changes,key=lambda x:x['block']) if (r['from_arm'],r['from_probe'],r['to_arm'],r['to_probe'],r['access'])==(old,op,new,np,k)))
        print(f'{old} probes={op} -> {new} probes={np}:  read {results[0]}   write {results[1]}')
