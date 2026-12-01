"""Exercise the local RT-Thread signal queue implementation with a host compiler."""

from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.parametrize("original", [False, True], ids=["fixed", "original-reproduces"])
def test_signal_queue_order_and_pending_bits(tmp_path, original):
    root = Path(__file__).resolve().parents[1] / "rt-thread"
    source = root / "components/lwp/lwp_signal.c"
    compiler = shutil.which("cc")
    if not source.is_file() or compiler is None:
        pytest.skip("requires local RT-Thread sources and a host C compiler")
    text = source.read_text()
    # Compile the actual queue functions and RT-Thread list operations.
    queue = text[text.index("static void sigqueue_enqueue("):]
    queue = queue[:queue.index("static void sigqueue_discard(")]
    if original:
        queue = queue.replace(
            "idx->ksiginfo.signo > siginfo->ksiginfo.signo",
            "idx->ksiginfo.signo >= siginfo->ksiginfo.signo",
        ).replace(
            "rt_list_insert_before(&idx->node, &siginfo->node)",
            "rt_list_insert_after(&idx->node, &siginfo->node)",
        )
    lists = (root / "include/rtservice.h").read_text()
    lists = lists[lists.index("#define rt_container_of"):]
    lists = lists[:lists.index("#define RT_SLIST_OBJECT_INIT")]
    harness = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#define rt_inline static inline
#define rt_typeof __typeof__
#define RT_NULL NULL
#define RT_TRUE 1
#define RT_FALSE 0
typedef int rt_bool_t;
typedef struct node { struct node *next, *prev; } rt_list_t;
typedef struct { uint64_t bits; } lwp_sigset_t;
typedef struct info {
    struct { int signo; } ksiginfo;
    rt_list_t node;
} *lwp_siginfo_t;
typedef struct queue {
    lwp_sigset_t sigset_pending;
    rt_list_t siginfo_list;
} *lwp_sigqueue_t;
#define _sigaddset(s,n) ((s)->bits |= UINT64_C(1) << ((n)-1))
#define _sigdelset(s,n) ((s)->bits &= ~(UINT64_C(1) << ((n)-1)))
'''
    main = r'''
int main(void)
{
    int a, b, c;
    const int signals[] = {1, 17, 28, 63};
    for (a = 0; a < 4; ++a)
    for (b = 0; b < 4; ++b)
    for (c = 0; c < 4; ++c)
    {
        struct queue q = {0};
        struct info items[3] = {0};
        int order[] = {signals[a], signals[b], signals[c]};
        int i, sig;
        rt_list_init(&q.siginfo_list);
        for (i = 0; i < 3; ++i)
        {
            items[i].ksiginfo.signo = order[i];
            sigqueue_enqueue(&q, &items[i]);
        }
        for (sig = 1; sig <= 63; ++sig)
        for (i = 0; i < 3; ++i)
        {
            int j, remains = 0;
            if (order[i] != sig) continue;
            assert(q.sigset_pending.bits & (UINT64_C(1) << (sig-1)));
            assert(sigqueue_dequeue(&q, sig) == &items[i]);
            for (j = i + 1; j < 3; ++j) remains |= order[j] == sig;
            assert(!!(q.sigset_pending.bits & (UINT64_C(1) << (sig-1))) == remains);
        }
        assert(q.sigset_pending.bits == 0);
        assert(rt_list_isempty(&q.siginfo_list));
        assert(sigqueue_dequeue(&q, 17) == NULL);
    }
    return 0;
}
'''
    test = tmp_path / "signal_queue.c"
    test.write_text(harness + lists + queue + main)
    binary = tmp_path / "signal_queue"
    subprocess.run([compiler, "-std=gnu99", str(test), "-o", str(binary)], check=True)
    result = subprocess.run([str(binary)], cwd=tmp_path, capture_output=True)
    assert (result.returncode != 0) == original, result.stderr.decode()


def test_riscv_user_return_signal_callbacks_are_schedulable():
    source = (
        Path(__file__).resolve().parents[1]
        / "rt-thread/components/lwp/arch/risc-v/rv64/lwp_gcc.S"
    )
    if not source.is_file():
        pytest.skip("requires local RISC-V LWP sources")
    text = source.read_text(encoding="utf-8")
    returning = text[text.index("arch_ret_to_user_impl:"):text.index("arch_signal_quit:")]
    assert returning.index("OPEN_INTERRUPT") < returning.index("call lwp_check_exit_request")
    assert returning.index("call lwp_thread_signal_catch") < returning.index("CLOSE_INTERRUPT")
    assert returning.index("CLOSE_INTERRUPT") < returning.index("RESTORE_ALL")
    restoring = text[text.index("arch_signal_quit:"):text.index("arch_thread_signal_enter:")]
    assert restoring.index("OPEN_INTERRUPT") < restoring.index("call arch_signal_ucontext_restore")
    assert restoring.index("call arch_signal_ucontext_restore") < restoring.index("CLOSE_INTERRUPT")
    entering = text[text.index("arch_thread_signal_enter:"):]
    assert entering.index("call arch_signal_ucontext_save") < entering.index("CLOSE_INTERRUPT")
    assert entering.index("CLOSE_INTERRUPT") < entering.index("mv sp, a0")
