"""Run the previous per-boot OLTP checks with this study's frozen initramfs."""
import csv
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'tests/proj63/route-db'))
import analyze

root = Path(sys.argv[1])
analyze.CPIO = 'd1e21a14194748a33b72da51dc02ba2376550b6176c633370463340503fea9f9'
plan = json.loads((root/'plan.json').read_text())
order = 'plain coop both pi pi both coop plain'.split()
assert plan['rows'] == [order] and plan['initrd'] == analyze.CPIO
fields = ['arm','commits','tps','p99_ms','p999_bin_ms','max_ms','jain','retries','zero_clients']
writer = csv.DictWriter(sys.stdout, fields, extrasaction='ignore',lineterminator='\n')
writer.writeheader()
for number,arm in enumerate(order,1):
    folder = root/f'01-{number:02}-{arm}'
    row,_,bins = analyze.boot(folder)
    assert row['arm']==arm
    row['p999_bin_ms'] = analyze.hist_quantile([(b['log_bin_center_ms'],b['events']) for b in bins],row['commits'],.999)
    writer.writerow(row)
