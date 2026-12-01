"""Fatal user traps must reach sleeping cleanup with interrupts enabled."""

from pathlib import Path
import shutil
import subprocess

import pytest


def test_user_fault_cleanup_can_schedule_without_changing_kernel_fault_state(tmp_path):
    source = Path(__file__).resolve().parents[1] / "rt-thread/libcpu/risc-v/common/trap.c"
    compiler = shutil.which("cc")
    if not source.is_file() or not compiler:
        pytest.skip("requires local RISC-V trap source and a host C compiler")
    text = source.read_text()
    function = text[text.index("static void _check_fault("):text.index("\nrt_inline rt_bool_t user_fault_fixable")]
    harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdarg.h>
typedef long rt_base_t;
typedef int rt_bool_t;
struct rt_hw_stack_frame { unsigned long xstatus, epc; };
struct thread { int lwp; };
typedef struct thread *rt_thread_t;
#define SR_PP 0x100
#define SR_IE 2
#define CSR_STATUS 0
#define LWP_USING_CORE_DUMP 1
static unsigned long status;
static int expected_user, exits, backtraces, cores;
static struct thread current = {1};
static rt_thread_t rt_thread_self(void) { return &current; }
static unsigned long csr_read_set(int csr, unsigned long bits)
{ unsigned long old = status; (void)csr; status |= bits; return old; }
static void csr_write(int csr, unsigned long value) { (void)csr; status = value; }
    static void rt_kprintf(const char *fmt, ...) { (void)fmt; }
    static void rt_hw_show_register(struct rt_hw_stack_frame *r)
    { (void)r; }
    static void arch_backtrace_uthread(rt_thread_t th)
{ assert(th == &current); assert(!!(status & SR_IE) == expected_user); backtraces++; }
static void lwp_core_dump(struct rt_hw_stack_frame *r, uint32_t adj)
{ (void)r; (void)adj; assert(status & SR_IE); cores++; }
static void sys_exit_group(int code) { assert(code == -1 && (status & SR_IE)); exits++; }
'''
    main = r'''
int main(void)
{
    struct rt_hw_stack_frame regs = {0, 0x1000};
    expected_user = 1; status = 0x40000;
    _check_fault(&regs, 0, "test user fault");
    assert(exits == 1 && cores == 1 && backtraces == 1 && status == 0x40000);
    expected_user = 0; regs.xstatus = SR_PP;
    _check_fault(&regs, 0, "test kernel fault");
    assert(exits == 1 && cores == 1 && backtraces == 2 && status == 0x40000);
    return 0;
}
'''
    path = tmp_path / "user_fault.c"
    path.write_text(harness + function + main)
    executable = tmp_path / "user_fault"
    subprocess.run([compiler, "-std=c99", str(path), "-o", str(executable)], check=True, capture_output=True)
    subprocess.run([str(executable)], check=True, capture_output=True)
