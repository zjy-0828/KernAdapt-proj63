"""Instrument entry for only the controlled kernel actors and user positive control."""
from pathlib import Path
import sys
p=Path(sys.argv[1]);s=p.read_text()
start=s.index('s32 BPF_STRUCT_OPS(lockcoop_select_cpu')
marker='\tif (is_percpu_kthread(p))'
index=s.index(marker,start)
s=s[:index]+'''	if ((p->comm[0] == 'p' && p->comm[1] == '6' && p->comm[2] == '3' &&
	     p->comm[3] == 'r' && p->comm[4] == 'o' && p->comm[5] == 'u') ||
	    (p->comm[0] == 'P' && p->comm[1] == '6' && p->comm[2] == '3' && p->comm[3] == 'n'))
		bpf_printk("NSELECT tid=%u prio=%d policy=%u allowed=%d",
			   tid, p->prio, p->policy, p->nr_cpus_allowed);
'''+s[index:]
p.write_text(s)
