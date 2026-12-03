"""Check the linked RISC-V port's early page-table and MPR handling."""

from pathlib import Path
import shutil
import subprocess

import pytest


def test_riscv_early_mmu_handles_runtime_width_and_virtual_page_tables(tmp_path):
    source = Path(__file__).resolve().parents[1] / "rt-thread/libcpu/risc-v/common/mmu.c"
    compiler = shutil.which("cc")
    if not source.is_file() or compiler is None:
        pytest.skip("requires the unified RISC-V port and a host C compiler")
    text = source.read_text(encoding="utf-8")
    early_start = text.index("static int mmu_map_early(")
    early = text[early_start:text.index("\n#ifdef MMU_PERCPU", early_start)]
    init_start = text.index("int rt_hw_mmu_map_init(")
    init = text[init_start:text.index("\nstatic void *mmu_v2p", init_start)]
    harness = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#define __riscv_xlen 64
#define RT_USING_SMART
#define RT_FALSE 0
#define RT_TRUE 1
#define ARCH_PAGE_SIZE 4096UL
#define ARCH_PAGE_SHIFT 12
#define ARCH_PAGE_MASK (ARCH_PAGE_SIZE - 1)
#define SUPPER_PAGE_SIZE (1UL << 21)
#define SUPPER_PAGE_MASK (SUPPER_PAGE_SIZE - 1)
#define VPN_BITS 9
#define VPN_MASK 511UL
#define PTE_BITS 10
#define PTE_V 1UL
#define PTE_ATTR_RWX 14UL
#define MMU_MAP_ERROR_VANOTALIGN -1
#define MMU_MAP_ERROR_NOPAGE -3
#define MMU_MAP_ERROR_CONFLICT -4
#define RT_HW_CACHE_FLUSH 0
#define KERNEL_VADDR_START (0UL - (1UL << 38))
typedef uintptr_t rt_ubase_t;
typedef size_t rt_size_t;
typedef uint8_t rt_uint8_t;
typedef int rt_bool_t;
typedef struct { uintptr_t start; size_t size; } *rt_aspace_t;
static unsigned rt_hw_arch_vaddr_width, satp_level_4k, satp_level_2M;
static uintptr_t offset;
static size_t rt_mpr_size;
static uintptr_t rt_mpr_start;
static uintptr_t pages[8][512] __attribute__((aligned(4096)));
static uintptr_t root[512] __attribute__((aligned(4096)));
static unsigned allocated;
static uintptr_t rt_kmem_pvoff(void) { return offset; }
static uintptr_t mmu_attr_fixup(uintptr_t attr) { return attr; }
static uintptr_t get_free_page(void)
{
    assert(allocated < 8);
    return (uintptr_t)pages[allocated++] + offset;
}
#define rt_memset memset
static void rt_hw_cpu_dcache_ops(int op, void *address, size_t size) {}
static uintptr_t get_top_vpn(uintptr_t va, unsigned level)
{
    return (va >> (VPN_BITS * level + ARCH_PAGE_SHIFT)) & VPN_MASK;
}
static void rt_aspace_init(rt_aspace_t space, void *start, size_t size, uintptr_t *table)
{
    space->start = (uintptr_t)start;
    space->size = size;
}
static void _init_region(void *address, size_t size)
{
    rt_mpr_start = (uintptr_t)address - rt_mpr_size;
}
'''
    main = r'''
int main(void)
{
    const unsigned widths[] = {39, 48, 57};
    for (unsigned i = 0; i < 3; ++i)
    {
        rt_hw_arch_vaddr_width = widths[i];
        satp_level_4k = (widths[i] - 12) / 9 - 1;
        satp_level_2M = satp_level_4k - 1;
        rt_mpr_size = (1UL << (widths[i] - 12)) * 32;
        uintptr_t io_start = 0UL - (1UL << 29);
        struct { uintptr_t start; size_t size; } space = {0};
        memset(root, 0, sizeof(root));
        assert(rt_hw_mmu_map_init((rt_aspace_t)&space, (void *)io_start,
                                 1UL << 29, root, 0) == 0);
        assert(space.start <= rt_mpr_start);
        assert(space.start <= KERNEL_VADDR_START);
        assert(space.size == 0UL - space.start);
        for (int active = 0; active < 2; ++active)
        {
            offset = active ? 1UL << 32 : 0;
            allocated = 0;
            memset(root, 0, sizeof(root));
            memset(pages, 0x55, sizeof(pages));
            uintptr_t va = KERNEL_VADDR_START;
            uintptr_t pa = 0x80200000;
            assert(mmu_map_early(root, satp_level_2M, va, pa, 15, active) == 0);
            uintptr_t *table = root;
            for (unsigned level = 0; level < satp_level_2M; ++level)
            {
                uintptr_t entry = table[get_top_vpn(va, satp_level_4k - level)];
                assert(entry & PTE_V);
                table = (uintptr_t *)(((entry >> PTE_BITS) << 12) - offset);
            }
            assert(table[get_top_vpn(va, 1)] == ((pa >> 12) << PTE_BITS | 15));
            assert(allocated == satp_level_2M);
        }
    }
    return 0;
}
'''
    test = tmp_path / "riscv_mmu.c"
    test.write_text(harness + early + init + main, encoding="utf-8")
    binary = tmp_path / "riscv_mmu"
    subprocess.run([compiler, "-std=gnu99", str(test), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], cwd=tmp_path, check=True, capture_output=True)


@pytest.mark.parametrize("percpu", [False, True])
def test_riscv_user_page_tables_do_not_inherit_early_identity_mapping(tmp_path, percpu):
    source = Path(__file__).resolve().parents[1] / "rt-thread/libcpu/risc-v/common/mmu.c"
    compiler = shutil.which("cc")
    if not source.is_file() or compiler is None:
        pytest.skip("requires the unified RISC-V port and a host C compiler")
    text = source.read_text(encoding="utf-8")
    start = text.index("void *rt_hw_mmu_pgtbl_create(void)")
    function = text[start:text.index("\n/**", start)]
    harness = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#define RT_USING_SMART
#define RT_CPUS_NR 2
#define ARCH_PAGE_SIZE 4096UL
#define ARCH_PAGE_SHIFT 12
#define VPN_BITS 9
#define VPN_MASK 511UL
#define USER_VADDR_START 0x1000UL
#define USER_VADDR_TOP 0x3ffffff000UL
#define RT_NULL NULL
#define PAGE_ANY_AVAILABLE 0
#define RT_HW_CACHE_FLUSH 0
#define rt_memcpy memcpy
#define rt_memset memset
typedef uintptr_t rt_ubase_t;
typedef size_t rt_size_t;
static unsigned satp_level_4k;
static uintptr_t kernel[2][512], user[2][512];
static struct { void *page_table; } rt_kernel_space = {kernel};
static unsigned rt_page_bits(size_t size) { return size > ARCH_PAGE_SIZE; }
static void *rt_pages_alloc_ext(unsigned bits, int flags)
{
    assert(bits <= 1);
    return user;
}
static void rt_hw_cpu_dcache_ops(int op, void *address, size_t size) {}
static uintptr_t get_top_vpn(uintptr_t va, unsigned level)
{
    return (va >> (VPN_BITS * level + ARCH_PAGE_SHIFT)) & VPN_MASK;
}
'''
    main = r'''
int main(void)
{
    for (satp_level_4k = 2; satp_level_4k <= 4; ++satp_level_4k)
    {
        for (unsigned cpu = 0; cpu < 2; ++cpu)
            for (unsigned i = 0; i < 512; ++i)
                kernel[cpu][i] = 0x1001UL + cpu * 0x100000 + i * 0x1000;
        memset(user, 0x55, sizeof(user));
        assert(rt_hw_mmu_pgtbl_create() == user);
        unsigned end = get_top_vpn(USER_VADDR_TOP - 1, satp_level_4k);
#ifdef MMU_PERCPU
        unsigned cpus = RT_CPUS_NR;
#else
        unsigned cpus = 1;
#endif
        for (unsigned cpu = 0; cpu < cpus; ++cpu)
            for (unsigned i = 0; i < 512; ++i)
                assert(user[cpu][i] == (i <= end ? 0 : kernel[cpu][i]));
    }
    return 0;
}
'''
    test = tmp_path / "riscv_user_page_tables.c"
    test.write_text(harness + function + main, encoding="utf-8")
    binary = tmp_path / "riscv_user_page_tables"
    flags = ["-DMMU_PERCPU"] if percpu else []
    subprocess.run([compiler, "-std=gnu99", *flags, str(test), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], cwd=tmp_path, check=True, capture_output=True)
