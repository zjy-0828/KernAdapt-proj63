# SPDX-License-Identifier: MIT
"""Use stage3 credential tuple and mount checks, without its private ioctls."""
from pathlib import Path
s=(Path(__file__).resolve().parents[1]/'stage3/udf-init.c').read_text()
s=s.replace('#include <errno.h>', '#include <errno.h>\n#include <sys/reboot.h>\n#include <sys/prctl.h>')
s=s.replace('sleep(15);','reboot(RB_AUTOBOOT);')
s=s.replace('REQ(strstr(line, "udf.ka_diag=1") != NULL);','')
s=s[:s.index('static int ctl(')]+s[s.index('static void attach('):]
s=s[:s.index('static void *worker(')]+s[s.index('static atomic_int ready, running;'):]
s=s.replace('REQ(!ctl(80));','').replace('REQ(ctl(80) == 0);','')
s=s.replace('	for (i = 1; i <= 4; i++)\n		contend(i);','')
s=s.replace('	pin(1 + a->role);','''	pin(1 + a->role);
	if (a->role == 2) {
		struct sched_param p = { .sched_priority = 50 };
		REQ(!sched_setscheduler(0, SCHED_FIFO, &p));
	} else {
		REQ(!prctl(PR_SET_NAME, "ka4-reader"));
	}''')
s=s.replace('		for (i = 0; i < 32; i++)','		usleep(8000);\n		for (i = 0; i < 32; i++)')
s=s.replace('			if (lookup(i, a->role, &a->observed) == A)','			if (i == 10) REQ(!prctl(PR_SET_NAME, "ka4-rest"));\n			if (lookup(i, a->role, &a->observed) == A)')
print(s)
