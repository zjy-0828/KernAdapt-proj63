import csv,sys,math
from pathlib import Path
root,audit = map(Path,sys.argv[1:])
def read(p):
    with p.open() as f: return list(csv.DictReader(f))
def equal(a,b):
    if not math.isclose(float(a),float(b),rel_tol=1e-12,abs_tol=1e-8):
        raise ValueError(f"disagree: {a} vs {b}")
metrics = {(r['boot'],r['case'],r['scope'],r['metric']):r['value'] for r in read(root/'metrics.csv')}
stats = read(audit/'per-boot.csv')
checks = 0
for r in stats:
    no = r['stem']
    for field,kind,scope,metric in [
        ('solo_read_ops_s','solo','read','operations_per_second'),('solo_write_ops_s','solo','write','operations_per_second'),
        ('writer_p99_ns','latency','writer','p99_wait_ns'),('writer_max_ns','latency','writer','max_wait_ns')]:
        equal(r[field],metrics[no,kind,scope,metric]); checks+=1
    b = sum(int(metrics[no,'latency','writer',f'r{i}_preunlock_boost']) for i in (0,1))
    equal(r['priority19_reader_samples'],b);checks+=1
writers = read(audit/'per-writer.csv')
for r in writers:
    who='W'+r['writer']
    for key,other in (
        ('attempts','requests_by_cut'),('grants','acquisitions_by_cut'),('completions','completions_by_cut'),
        ('waiting_at_cut','waiting_at_cut'),('pending_age_ns','max_age_pending_at_cut_ns'),
        ('max_peer_grants_during_wait','max_peer_acquires_during_sampled_wait'),
        ('requests_observing_active_reader','requests_observing_live_readers')):
        equal(metrics[r['stem'],r['case'],who,other],r[key]);checks+=1
    for i in (0,1):
        for key,other in (('attempts','requests'),('read_grants','acquisitions_by_cut'),('read_pending','waiting_at_cut')):
            equal(r[f'r{i}_{key}'],metrics[r['stem'],r['case'],f'R{i}',other]);checks+=1
print(len(stats),"boots;",len(writers),"writer-windows;",checks,"cross-implementation checks passed")
