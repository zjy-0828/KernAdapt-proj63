from pathlib import Path
from hashlib import sha256
import json,sys
def get(p): return json.loads(p.read_text())
f,i=map(Path,sys.argv[1:])
protos=[get(p/'protocol.json') for p in (f,i)]
assert protos[0]['run_id'] != protos[1]['run_id']
digests=set()
for d,m in zip((f,i),protos):
    records=[get(d/(x['stem']+'.json')) for x in m['boot_plan']]
    assert all(z['status']=='exited' and z['exit']==0 for z in records)
    assert all(a['utc_end'] <= b['utc_start'] for a,b in zip(records,records[1:]))
    for item in records:
        raw = (d/(item['stem']+'.serial.txt')).read_bytes()
        assert sha256(raw).hexdigest()==item['serial_sha'] and item['serial_sha'] not in digests
        digests.add(item['serial_sha'])
    print(m['purpose'],len(records),m['run_id'],records[0]['utc_start'],records[-1]['utc_end'])
assert len(digests)==72
assert get(f/(protos[0]['boot_plan'][-1]['stem']+'.json'))['utc_end'] < get(i/(protos[1]['boot_plan'][0]['stem']+'.json'))['utc_start']
print("72 distinct full serial byte streams; two disjoint timing periods; complete paired order in each batch.")
