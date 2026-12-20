from pathlib import Path
import json,sys,subprocess,os,datetime
p=Path(__file__).resolve().parent
s=p.parent
sys.path.insert(0,str(s/'final-repo/tests/proj63/stage3'))
import pressure_check as pc
from guest import boot,digest
imgs={a:s/('first01/P' if a=='P' else 'press03-'+a) for a in 'NWRP'}
for i in imgs.values():subprocess.run(['sha256sum','--quiet','-c','files.sha256'],cwd=i,check=True)
prev=None
for n,order in enumerate('NWPR WRNP RPWN PNRW PNRW RPWN WRNP NWPR RP PR PR RP'.split(),1):
 for a in order:
  g=p/'boots'/f'{n:02}-{a}'
  k=imgs[a]/'bzImage'
  mode=3 if n<=8 else 2
  print(datetime.datetime.now().isoformat(),g.name,flush=True)
  if not g.exists():boot(g,k,s/'busy.cpio',6,f'ka_pressure={mode}',['KA_PRESSURE END'],120)
  r=pc.boot(g,{'R' if a=='P' else a:digest(k)})
  m=json.loads((g/'monotonic.json').read_text())
  assert m['boot']==r['boot'] and m['end']>m['start'] and (not prev or prev['boot']==m['boot'] and prev['end']<m['start'])
  prev=m
print('PASS',flush=True)
