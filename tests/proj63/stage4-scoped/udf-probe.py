# SPDX-License-Identifier: GPL-2.0
"""Instrument an isolated guest only. Bound the observation window."""
from pathlib import Path
p=Path('fs/udf/inode.c')
s=p.read_text()
assert s.count('ka_thread_read_end(')==1
s=s.replace('	struct ka_reader cred = {};','	struct ka_reader cred = {};\n	int observed = -1;')
s=s.replace('	ka_thread_read_end(&sbi->s_cred_lock, &cred);','''	if (!strcmp(current->comm, "ka4-reader")) {
		u64 limit = ktime_get_ns() + 100000000ULL;

		while (READ_ONCE(current->prio) != 49 && ktime_get_ns() < limit)
			cpu_relax();
		observed = READ_ONCE(current->prio);
	}
	ka_thread_read_end(&sbi->s_cred_lock, &cred);
	if (observed >= 0)
		pr_info("UDF_PI lock=%p effective=%d restored=%d\\n",
			&sbi->s_cred_lock, observed, current->prio);''')
p.write_text(s)
