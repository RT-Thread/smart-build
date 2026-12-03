"""Exercise the linked serial TCSETS path without UART hardware."""

from pathlib import Path
import shutil
import subprocess

import pytest


def test_software_termios_changes_preserve_uart_receive_fifo(tmp_path):
    source = Path(__file__).resolve().parents[1] / "rt-thread/components/drivers/serial/dev_serial.c"
    compiler = shutil.which("cc")
    if not source.is_file() or not compiler:
        pytest.skip("requires linked RT-Thread serial sources and a host compiler")
    text = source.read_text()
    start = text.index("        case TCSETAW:", text.index("static rt_err_t rt_serial_control("))
    block = text[start:text.index("#ifndef RT_USING_TTY", start)]
    harness = r'''
#define _DEFAULT_SOURCE
#include <assert.h>
#include <errno.h>
#include <string.h>
#include <termios.h>
#include <sys/ioctl.h>
#define RT_NULL NULL
#define RT_EOK 0
#define RT_EINVAL 22
#define RT_ENOSYS ENOSYS
#define DATA_BITS_5 5
#define DATA_BITS_6 6
#define DATA_BITS_7 7
#define DATA_BITS_8 8
#define STOP_BITS_1 1
#define STOP_BITS_2 2
#define PARITY_NONE 0
#define PARITY_ODD 1
#define PARITY_EVEN 2
#define rt_memcmp memcmp
struct serial_configure { int baud_rate, data_bits, stop_bits, parity; };
struct rt_serial_device;
struct operations { int (*configure)(struct rt_serial_device *, struct serial_configure *); };
struct rt_serial_device { struct serial_configure config; struct operations *ops; };
static int calls, configure_error;
static int configure(struct rt_serial_device *dev, struct serial_configure *cfg)
{ (void)dev; (void)cfg; ++calls; return configure_error; }
static int _get_baudrate(speed_t speed) { return speed == B115200 ? 115200 : 9600; }
static void _termio_to_termios(void *args, struct termios *out)
{ (void)args; (void)out; assert(0); }
static int control(struct rt_serial_device *serial, int cmd, void *args)
{
    int ret = 0;
    switch(cmd)
    {
'''
    main = r'''
    }
    return ret;
}
int main(void)
{
    struct operations ops = {configure};
    struct rt_serial_device serial = {{115200, 8, 1, 0}, &ops};
    struct termios t;
    memset(&t, 0, sizeof(t));
    t.c_cflag = CS8;
    cfsetospeed(&t, B115200);
    assert(control(&serial, TCSETS, &t) == 0);
    assert(calls == 0); /* No UART/FIFO reset for unchanged hardware settings. */
    t.c_lflag = ICANON | ECHO; t.c_cc[VMIN] = 1;
    assert(control(&serial, TCSETS, &t) == 0 && calls == 0);
    t.c_lflag = 0; t.c_cc[VMIN] = 0; t.c_cc[VTIME] = 1;
    assert(control(&serial, TCSETSW, &t) == 0 && calls == 0);
    cfsetospeed(&t, B9600);
    assert(control(&serial, TCSETS, &t) == 0 && calls == 1);
    assert(serial.config.baud_rate == 9600);
    t.c_cflag |= CSTOPB;
    configure_error = -5;
    assert(control(&serial, TCSETS, &t) == -5 && calls == 2);
    assert(serial.config.stop_bits == 1);
    return 0;
}
'''
    path = tmp_path / "serial_termios.c"
    path.write_text(harness + block + main)
    executable = tmp_path / "serial_termios"
    subprocess.run([compiler, "-std=c89", str(path), "-o", str(executable)], check=True, capture_output=True)
    subprocess.run([str(executable)], cwd=tmp_path, check=True, capture_output=True)
