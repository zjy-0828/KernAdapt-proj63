"""Create a separate DB diagnostic cpio from the exact frozen timed cpio input list."""
from pathlib import Path
import subprocess,sys,hashlib
here=Path(__file__).resolve().parent
lab=Path(sys.argv[1]).resolve()
base=Path(sys.argv[2]).resolve()
out=Path(sys.argv[3]).resolve()
text=(here/'guest-init').read_text()
text=text.replace('both) opts="--mutex-pi"','both) opts="--mutex-pi-trace"')
i=text.index('if test "$arm" = trace; then');j=text.index('\nuptime_mark end',i)
text=text[:i]+'. /diag-window.sh'+text[j:]
init=out.with_suffix('.init');init.write_text(text)
clock=out.with_suffix('.clock')
subprocess.run(['gcc','-static','-Os',str(here/'diag-clock.c'),'-o',str(clock)],check=True)
lines=[]
for line in base.with_suffix('.list').read_text().splitlines():
    if line.startswith('file /init '):
        line=f'file /init {init} 0755 0 0'
    lines.append(line)
lines += [f'file /bin/diag-clock {clock} 0755 0 0',f'file /diag-window.sh {here/"diag-window.sh"} 0644 0 0']
listing=out.with_suffix('.list');listing.write_text('\n'.join(lines)+'\n')
with out.open('xb') as f:
    subprocess.run([str(lab/'build-native/usr/gen_init_cpio'),'-t','0',str(listing)],stdout=f,check=True)
print(hashlib.sha256(out.read_bytes()).hexdigest(),out)
