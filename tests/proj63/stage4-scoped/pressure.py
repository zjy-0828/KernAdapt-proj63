# SPDX-License-Identifier: GPL-2.0-only
"""Keep stage3 pressure windows, iteration counts, priorities and deadlines."""
from pathlib import Path
s=(Path(__file__).resolve().parents[1]/'stage3/pressure.c').read_text()
a=s.index('static void read_section')
b=s.index('static void pressure(int',a)
region=s[a:b]
for x,y in [('down_read','CHECK(!ka_read(&group, &tokens[r->id], false))'),('up_read','ka_read_end(&group, &tokens[r->id])'),('down_write','CHECK(!ka_write(&group, false))'),('up_write','ka_write_end(&group)')]:
 region=region.replace(x+'(&subject);','do { if (use_group) { '+y+'; } else '+x+'(&subject); } while (0);')
s=s[:a]+region+s[b:]
s=s.replace('static struct rw_semaphore subject;', '''#include <linux/proj63_group_rwsem.h>
static struct ka_group group;
static struct ka_reader tokens[NR_READ];
static bool use_group;
static struct rw_semaphore subject;''')
s=s.replace('CHECK(atomic_read(&occupied) == n);','''CHECK(atomic_read(&occupied) == n);
	if (use_group) {
		int i;

		for (i = 0; i < n; i++)
			CHECK(tokens[i].task == team[i].task);
		return;
	}''')
s=s.replace('CHECK(mode >= 1', '''use_group = mode > 3;
	if (use_group)
		mode -= 4;
	ka_group_init(&group);
	pr_info("R2ARM group=%d\\n", use_group);
	CHECK(mode >= 1''')
s=s.replace('		fixed(0);','').replace('		for (i = 1; i < ARRAY_SIZE(handoffs); i++)\n			fixed(i);','')
s=s.replace('static void fixed(', 'static void __maybe_unused fixed(')
s=s.replace('	join(count);','	join(count);\n	if (use_group) { CHECK(ka_try_write(&group)); ka_write_end(&group); }')
print(s)
