"""Apply two observational log points to an isolated BPF source copy."""
from pathlib import Path
import sys
p=Path(sys.argv[1]);s=p.read_text()
branch='''		if (copy.key.kind == LOCK_KEY_PRIVATE_FUTEX && p->comm[0] == 'P' && p->comm[1] == '6')
			bpf_printk("NEST tid=%u addr=%llx scope=%llx anchor=%d selected=%d reason=%d",
				   tid, copy.key.addr, copy.key.scope_id, copy.anchor_cpu, copy.anchor_cpu, 0);
'''
marker='\t\t\tdiag_record_anchor_direct(p, copy.anchor_cpu);'
assert s.count(marker)==1
s=s.replace(marker,branch+marker)
marker='\tdiag_record_fallback(p, diag_anchor_cpu, cpu, diag_fallback_reason);'
assert s.count(marker)==1
s=s.replace(marker,'''	if (diag_fallback_reason == DIAG_FALLBACK_CPUMASK &&
	    p->comm[0] == 'P' && p->comm[1] == '6' && copy.key.kind == LOCK_KEY_PRIVATE_FUTEX)
		bpf_printk("NEST tid=%u addr=%llx scope=%llx anchor=%d selected=%d reason=%d",
			   tid, copy.key.addr, copy.key.scope_id, diag_anchor_cpu, cpu, diag_fallback_reason);
'''+marker)
p.write_text(s)
