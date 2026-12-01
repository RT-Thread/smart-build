# Terminal Integration Tests

The opt-in runner exercises terminal input, decoded VT screens, independent
application state, and exact saved bytes on a disposable QEMU rootfs copy.
It does not run as part of `python -m pytest` or `qemu-smoke`.

## Setup And Run

Build `rootfs.img` and `rtthread.bin` with tmux and MC first. Install the host
test dependencies separately from smart-build:

```sh
python -m pip install -r tests/runtime/requirements.txt
npm --prefix tests/runtime ci --ignore-scripts
python tests/runtime/run.py --list
python tests/runtime/run.py --preflight --machine qemu-virt-riscv64
python tests/runtime/run.py --machine qemu-virt-riscv64 --case TM-01 --case MC-01
python tests/runtime/run.py --machine qemu-virt-riscv64 --priority P0
```

The validated RISC-V baseline on October 18, 2026 uses 256 MC entries:

```sh
SBUILD_MC_LARGE_COUNT=256 \
  python tests/runtime/run.py --machine qemu-virt-riscv64 --priority P0
```

See `documentation/reports/qemu-virt-riscv64-tui-validation-2026-10-18.md`
for the complete result and root-cause notes. K230 builds are independent of
the QEMU TUI runner:

```sh
./smart-build doctor --machine k230
./smart-build build all --machine k230
```

The build produces `build/k230/images/k230-sdcard.img` and its checksum and
manifest. Flashing and serial validation require a connected K230D board and
are not performed by this runner.

Node.js, `debugfs`, the selected QEMU binary, and the board's installed cross
compiler are also required. The runner compiles a test-only POSIX observation
probe, injects it and fixtures into the copied image, and exposes its control
port on host loopback only. It terminates only its own QEMU process. Original
kernel/rootfs images and real hardware are not modified.

## Results And Limits

Evidence is under `build/<machine>/logs/tui-tests/<run-id>/`: `serial.bin`,
separate timestamped input/control events, VT cell JSON and PNG checkpoints,
fixture and environment manifests, `results.json`, and `report.md`.

`--list` distinguishes implemented cases (`READY`) from `NOT_IMPLEMENTED`.
READY means executable, not validated. The complete catalogue contains 82
projects; not all have implementations. A run stops after its first failure,
retains that evidence, and does not silently retry. Unexecuted or unimplemented
cases are never PASS; a selected incomplete suite exits nonzero. Preflight
success alone is not an application test result.

Mouse events use the protocol requested by the application and enter the real
UART channel. tmux queries and file reads use the separately logged control
channel. Resize uses an explicit TTY `TIOCSWINSZ` notification; it does not
prove automatic propagation from a physical terminal. Decoded PNGs are not an
approved human screenshot baseline. AArch64 runs the same case
catalogue; both `qemu-virt-aarch64` and `qemu-virt-riscv64` need `rootfs.img` with
tmux, mc and ncurses built. This runner does not operate board serial ports or
flash hardware.

On `qemu-virt-aarch64` the P0 catalogue passes except the cases that create
eight panes and then rotate or resize them (`TM-06`, `TM-08`, `IN-02`, `IN-08`):
one pane's shell exits under that load, and `IN-08` additionally reports a tmux
user fault. Eight panes alone (`TM-05`, `TM-07`, `TM-14`) and every mc, editor,
and single-pane input case pass. Panes running a plain blocking-read probe
survive the same resizes, so the trigger is the shell/pty interaction in the
kernel rather than the test harness. `qemu-virt-riscv64` passes `TM-06`.


Current RISC-V limits are recorded as non-PASS results: the 2048-entry MC
extension reaches a user fault in MC's quick-search panel allocation; MC
optional subshell/archive paths are blocked by RT-Thread PTY behavior; non-wide
ncurses renders the Chinese filename as question marks; and some mcedit
multi-buffer, external-command, and mouse-drag paths are blocked by the
current keymap or TTY behavior. These are separate from the ASCII P0 result.
