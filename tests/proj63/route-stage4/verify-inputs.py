#!/usr/bin/env python3
"""Verify extracted artifact bytes, the two effective configs and embedded PID1/scheduler."""
from pathlib import Path
import hashlib,json,sys
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def ck(v,reason):
 if not v:raise ValueError(reason)
def members(raw):
 i=0;seen={}
 while i+110<=len(raw):
  ck(raw[i:i+6] in (b'070701',b'070702'),'newc')
  v=[int(raw[i+6+j*8:i+14+j*8],16) for j in range(13)]
  size,n=v[6],v[11];end=i+110+n;name=raw[i+110:end-1].decode();data=(end+3)&~3
  ck(n>0 and data+size<=len(raw),'newc length')
  if name=='TRAILER!!!':return seen
  ck(name not in seen,'duplicate newc entry');seen[name]=hashlib.sha256(raw[data:data+size]).hexdigest();i=(data+size+3)&~3
 raise ValueError('missing trailer')
p,fr=map(Path,sys.argv[1:]);m=json.loads(fr.read_text());cs=[]
for arm in ('off','on'):
 ck(sha(p/arm/'bzImage')==m['images'][arm]['sha'] and sha(p/arm/'config')==m['images'][arm]['config'],arm+' artifact identity')
 cs.append(dict(l.split('=',1) for l in (p/arm/'config').read_text().splitlines() if l.startswith('CONFIG_')))
ck({k for k in set(cs[0])|set(cs[1]) if cs[0].get(k)!=cs[1].get(k)}=={'CONFIG_PROJ63_RWLOCK_PI'},'effective Kconfig difference')
cp=p/'functional.cpio';ck(sha(cp)==m['initrd_sha'] and sha(p/'scx_lockcoop')==m['tool_sha'],'tool and root fs')
entries=members(cp.read_bytes());ck(entries['bin/scx_lockcoop']==m['tool_sha'] and entries['init']==sha(p/'source/guest-init'),'actual scheduler/PID1')
print('two image/config identities and embedded common scheduler/PID1 verified')
