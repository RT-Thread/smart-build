**English** | [中文](README_zh.md)

# smart-build documentation

This directory contains public documentation for users and extension authors.
It describes the behavior available in the current source tree.

English files without a language suffix are the default. Chinese translations
use the `_zh.md` suffix, and each page links to its counterpart.

## Use smart-build

- [Opt-in terminal integration tests](testing/tui-runtime.md): UART input, VT
  checkpoints, file assertions, coverage states, and current limits.

- [Getting started](getting-started.md)
- [Configuration](configuration.md)
- [Command reference](commands.md)
- [Troubleshooting](troubleshooting.md)
- [Compatibility and current limitations](compatibility.md)

The configuration guide covers toolchain version selection and downloads, both the workspace menu and target-specific
configuration, including native Kconfig for independent RT-Thread SCons packages.
The command reference describes planning progress before tasks start, verbose
task output, and detailed RT-Thread kernel builds.

The supported boards guide covers the default QEMU-supplied device tree on
the AArch64 and RISC-V virt boards. The command reference covers custom DTS
and DTB conversion, QEMU DTB capture, and launch-time tree selection.
Those virt kernels also expose the parsed OFW tree read-only through
`/proc/device-tree`.

Incremental builds validate output contents and restore cached execution metadata.
The compatibility guide documents cache format changes, preparation-tree exceptions,
and the raw file checksum fields in the build manifest.

The command reference also documents the optional Buildroot package import workflow. Buildroot is
used to select packages; imported packages use smart-build metadata and fetch
their upstream sources during normal builds. A never-import list blocks C
libraries, Linux kernel packages, packages that need kernel features
RT-Thread Smart does not provide, and previously removed imports.

Full rootfs assembly starts from the BusyBox base. An explicitly selected
package may replace an applet link that points to that base's `/bin/busybox`;
other existing symlinks and conflicting files remain errors.

The checked-in BusyBox configuration follows the RT-Smart capability floor
shared by `qemu-virt-riscv64` and K230. Applets that require Linux virtual
consoles, kernel modules, namespaces, swap/loop devices, inotify, hardware
ioctls, or Linux identity switching are disabled and do not create symlinks.
The supported command set still uses BusyBox applet symlinks.

On `qemu-virt-riscv64`, a rootfs profile that selects tmux supports an
interactive tmux pane after boot. See [Troubleshooting](troubleshooting.md)
for PTY prerequisites and runtime checks.
The tmux `pipe2` workaround is enabled only with target musl 1.2.5 or earlier.
Normal tmux sessions do not write debug log files.
The [command reference](commands.md) describes external QEMU runtime checks
for BusyBox, tmux, mc (including mcedit), and QuickJS, with cases stored under
each package and a disposable rootfs copy used for every run.

## Extend smart-build

- [Using packages](packages/using-packages.md)
- [Adding a package](packages/creating-package.md)
- [Package description reference](packages/package-yaml.md)
- [Backend and target extension contracts](extending-backends.md)
- [Supported boards](boards/supported-boards.md)
- [Adding board support](boards/creating-board.md)
- [Root filesystem support](rootfs/rootfs-options.md)
- [Adding a root filesystem type](rootfs/creating-rootfs.md)
- [Product profile proposals](profiles/profile-proposals.md)
- [Embedded open-source package candidates](profiles/embedded-open-source-packages.md)

The supported-board guide also covers the physical K230 target, whose kernel
build uses the Env SDK RISC-V toolchain and mounts the SD-card ext4 configured
rootfs. Its board defconfig selects the `basic` BusyBox rootfs without
application packages by default; dynamic or mixed builds of `full` or `minimal`
copy the matching soft-float musl/GCC runtime and all declared package
shared-library variants,
enables procfs and AF_UNIX local sockets for POSIX IPC, and does not provide a
QEMU smoke profile. The kernel mounts `/proc` during filesystem initialization;
BusyBox `mount` can report the mount table, while `rcS` owns the `/dev/shm`
tmpfs mount. The K230D time CSR is configured at 25 MHz with a 1 kHz OS tick;
MSH remains enabled, so its normal interactive `tshell` startup may print
`msh />`. This is the RT-Thread kernel shell prompt, not a rootfs mount or
network error. The LWP init debug countdown is disabled, while BusyBox `ash`
is also started by the rootfs init script.
When lwIP and netdev are enabled, RT-Thread Smart also enables the common IPv4
loopback interface `lo` through `RT_LWIP_USING_LOOPBACK`; this provides local
`127.0.0.1` networking but does not provide external Ethernet connectivity.

For K230 image packaging, `boards/k230/firmware/` contains the pinned boot
components needed by the image packager. smart-build combines them with the
common kernel and rootfs artifacts in-tree; a K230 SDK checkout or vendor image
script is not required.

The standalone `scripts/run-k230-qemu.sh` launches the K230 kernel and rootfs
artifacts with an external `~/qemu-k230` installation. The [board guide](boards/supported-boards.md)
records why this QEMU model does not currently reach an RT-Thread shell or
mount the ext4 rootfs.

Requirements, internal architecture, implementation plans, review records, and
internal automation instructions are not part of this public documentation.
