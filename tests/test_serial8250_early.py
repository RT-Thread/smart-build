"""Check the linked driver's NS16550 early-console register layout."""

from pathlib import Path
import shutil
import subprocess

import pytest


def test_ns16550_early_console_defaults_and_device_tree_overrides(tmp_path):
    source = (
        Path(__file__).resolve().parents[1]
        / "rt-thread/components/drivers/serial/device/8250/early.c"
    )
    compiler = shutil.which("cc")
    if not source.is_file() or compiler is None:
        pytest.skip("requires the local 8250 driver and a host C compiler")
    text = source.read_text(encoding="utf-8")
    start = text.index("static rt_err_t ns16550_early_setup(")
    function = text[start:text.index("\nRT_FDT_EARLYCON_EXPORT(ns16550a", start)]
    harness = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#define RT_NULL ((void *)0)
#define RT_EINVAL 22
#define PORT_MMIO 1
#define PORT_MMIO16 2
#define PORT_MMIO32 4
typedef int rt_err_t;
typedef uint32_t rt_uint32_t;
struct rt_fdt_earlycon { void *fdt; int nodeoffset; };
struct serial8250 { unsigned regshift, iotype; };
static struct serial8250 early_serial8250;
static int width_property = -1, shift_property = -1, setup_calls;
static void common_init(struct serial8250 *serial, struct rt_fdt_earlycon *con)
{
    serial->iotype = PORT_MMIO32;
}
static int fdt_getprop_u32(void *fdt, int node, const char *key, unsigned *out, void *unused)
{
    int value = !strcmp(key, "reg-shift") ? shift_property : width_property;
    if (value < 0) return -1;
    *out = value;
    return 0;
}
static int serial8250_early_fdt_setup(struct serial8250 *serial,
                                    struct rt_fdt_earlycon *con, const char *options)
{
    ++setup_calls;
    return 0;
}
'''
    main = r'''
int main(void)
{
    struct rt_fdt_earlycon con = {0};
    assert(ns16550_early_setup(&con, "") == 0);
    assert(early_serial8250.regshift == 0);
    assert(early_serial8250.iotype == PORT_MMIO);
    const int widths[] = {1, 2, 4};
    for (int i = 0; i < 3; ++i)
    {
        width_property = widths[i];
        shift_property = i;
        assert(ns16550_early_setup(&con, "") == 0);
        assert(early_serial8250.regshift == i);
        assert(early_serial8250.iotype == widths[i]);
    }
    width_property = 3;
    assert(ns16550_early_setup(&con, "") == -RT_EINVAL);
    assert(setup_calls == 4);
    return 0;
}
'''
    test = tmp_path / "serial8250_early.c"
    test.write_text(harness + function + main, encoding="utf-8")
    binary = tmp_path / "serial8250_early"
    subprocess.run([compiler, "-std=gnu99", str(test), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], cwd=tmp_path, check=True, capture_output=True)
