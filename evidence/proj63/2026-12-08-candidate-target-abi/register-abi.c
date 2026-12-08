/* Compile-only check against exported target UAPI and libbpf's register macros. */
#include <linux/bpf.h>
#include <asm/ptrace.h>
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>
unsigned long arg1(struct pt_regs *r) { return PT_REGS_PARM1(r); }
unsigned long arg2(struct pt_regs *r) { return PT_REGS_PARM2(r); }
unsigned long retval(struct pt_regs *r) { return PT_REGS_RC(r); }
