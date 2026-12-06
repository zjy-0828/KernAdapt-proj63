#!/usr/bin/env python3
import csv,json,sys
from pathlib import Path
rows=json.loads(Path(sys.argv[1]).read_text())
for r in rows:
 if r['mode']!='trace':continue
 first=r['fifo'][0];print(f"{r['arm']:6s} public={first['public_sem']} backend={first['backend']} H={first['waiter']} L={first['owner']} wait_ns={first['start']} donate_ns={first.get('donated')} restore_ns={first.get('restored')}")
 print(f"  Real EXT writer slice increases per trial: {[i['actual'] for i in r['ordinary']]}. Active reader guard donation snapshots: {len(r['reader_donation_snapshots'])}. New grants after last cancellation: {r['cancel_actions_after']} in {r['post_cancel_ns']/1e6:.3f}ms.")
for r in csv.DictReader(open(sys.argv[2])):
 if r['metric']=='p99_wait_ns' and r['case']=='latency': print(r['from_arm'],r['to_arm'],'paired median p99 change (%)',r['paired_pct_median'])
