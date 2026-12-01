**English** | [中文](troubleshooting_zh.md)

# Troubleshooting

## Toolchain is not found

Run `./smart-build toolchain list --machine <machine>` to see every compatible
version and its state. Toolchains are discovered from a configured
`TOOLCHAIN_PATH`, Env SDK's `~/.env/tools/scripts/packages`, and the repository's
`downloads/toolchains/` cache. If a downloadable version is missing, run
`./smart-build toolchain install --machine <machine> --version <version> --yes`.
An arbitrary compiler on `PATH` does not replace the declared toolchain.
For `k230`, confirm that the Env SDK package
`~/.env/tools/scripts/packages/riscv64-linux-musleabi-gcc-latest` exists, or
set `TOOLCHAIN_PATH` to an equivalent root.

## Dynamic executable cannot start

Inspect `build/<machine>/staging/rootfs-minimal/lib/` and confirm that the
selected toolchain's loader, `libc.so`, `libgcc_s.so.1`, and any required
`libatomic.so.1` or `libstdc++.so.6` are present. For a package shared library,
also check that its unversioned, SONAME, and versioned `.so` files were declared
in `install.libraries` and appear in the rootfs manifest. Rebuild after changing
the board loader or package metadata. The executable must also have no
build-host paths in its `RPATH` or `RUNPATH`.

## K230 boot component or checksum fails

The K230 image stage reads the board-owned boot components from
`boards/k230/firmware/` and verifies their SHA-256 values before packaging. Run
`./smart-build doctor --machine k230` to check the component set. If a checksum
fails, restore the matching board file or update its board metadata together
with an intentional firmware revision. No K230 SDK checkout, SDK script, or
`K230_SDK_ROOT` setting is used by this stage.

The generated `k230-sdcard.img` is a whole-device image and must be
written to the whole TF/SD device. The K230D kernel expects its ext4 root
filesystem on `sd0p0`, the first MBR partition at 16 MiB. RT-Thread uses zero-based
partition device names. If mounting fails, confirm
that the whole image, rather than a single file from it, was written to the card
and check the boot log for SDIO and `sd0p0` registration errors.

## RT-Thread BSP is missing

Check that the repository-root `rt-thread` path exists and contains
`bsp/<board.yaml bsp value>`. A symbolic link to a local RT-Thread checkout is
supported.

## Kernel package update fails

Run `./smart-build doctor --machine <machine>` and confirm both `env-pkgs` and
`env-package-index` pass. Kernel packages are selected by
`boards/<machine>/kernel_defconfig` and installed by:

```sh
cd rt-thread/bsp/<bsp>
~/.env/tools/scripts/pkgs --force-update
```

Review `build/<machine>/logs/kernel-packages.log`, the BSP
`packages/pkgs_error.json`, network access, and whether the selected version
exists in the installed Env package index. Use `smart-build configure kernel`
to choose another package version. Warnings about removed package directories
identify entries that contained `SConscript` but were absent from `pkgs.json`.

## Package download fails

Downloaded archives are cached under `downloads/`. Check network and proxy
settings, the URL in `package.yaml`, and the declared SHA256. Remove only the
affected invalid archive, or use `./smart-build download-clean` to remove the
whole download cache.

The current package downloader may retry through a local proxy at
`127.0.0.1:10808` after a direct failure. There is no CLI offline switch yet.

## Image format is not implemented

Select ext4 in `menuconfig`. FAT and romfs are present in configuration but the
current image executor cannot create them.

## A target reports an unknown task

First confirm that the target matches the configured rootfs. For example,
`full-rootfs` requires the full rootfs selection. Some unsupported target and
configuration combinations currently reach an internal-style error; use
`build rootfs` for the active selection.

## A task is unexpectedly skipped

Delete the selected machine's build directory with `./smart-build clean` and
retry. The current cache checks that outputs exist but does not verify their
stored content checksum when deciding a hit.

## QEMU smoke passes but a subsystem failed

Read `build/<machine>/logs/qemu-smoke.log`. The current pass condition accepts a
known RT-Thread banner or shell marker and does not treat every driver, mount,
or network error as a smoke failure.

## tmux exits without a TUI

tmux on RT-Thread needs POSIX sockets, AF_UNIX, the terminal layer, and a mounted
PTY filesystem. On `qemu-virt-aarch64`, `qemu-virt-riscv64` and K230, check that
`/dev/pts` exists and the boot log contains a successful `ptyfs` mount. The mount
comes from the board `kernel-overlay/applications/mnt.c`; a board that enables
`CONFIG_RT_USING_DFS_PTYFS` without that overlay cannot create tmux panes. The board kernel defconfig must
also contain `CONFIG_RT_USING_POSIX_SOCKET=y` and `CONFIG_RT_USING_AF_UNIX=y`.
The tmux package accepts an existing socket directory when RT-Thread cannot
resolve it with `realpath()`, so use the default `tmux` command after rebuilding
the package rather than working around the issue with `tmux -S`.

If the error is `socketpair failed`, rebuild the kernel with POSIX socket and
AF_UNIX support. If it is `fork failed`, fix the `/dev/pts` mount first.

A pane whose shell exits while panes are being rotated or resized is a kernel
issue, not a tmux configuration problem: the process-directed signal path must
discard signals whose disposition is "ignore" (SIGWINCH is ignored by default)
instead of queuing them, because a queued signal makes a blocked `read()` abort
with `EINTR`. Verify with `TM-06` on `qemu-virt-riscv64` before treating a
`qemu-virt-aarch64` pane exit as a smart-build regression. Validate
on `qemu-virt-aarch64` and `qemu-virt-riscv64` before writing the K230 image to
an SD card.

## Large reads fail with ENOMEM

The user syscall path copies data through one kernel bounce buffer sized by the
request. A single multi-megabyte `read()` therefore needs that much free
contiguous kernel heap; on a fragmented heap it fails with `ENOMEM` even though
plenty of memory is free. Read in bounded chunks (64 KiB is a good size) when a
buffer may be large, which is what the terminal test probe and tmux do. The
pattern is confirmed on `qemu-virt-aarch64`, whose kernel heap is a memheap:
after unpacking a few thousand files, a 4 MiB read starts failing.

Do not "fix" this by capping the request inside the kernel: a silent short read
breaks programs that assume one `read()` returns a whole protocol message. tmux
faults on attach when the cap is applied. Applications own the chunk size.

## mc starts with no output

The RISC-V mc package builds subshell support as optional because the default
subshell creates a second PTY that can block on RT-Thread. The normal `mc`
command starts the file manager without that subshell; rebuild the package and
rootfs rather than relying on `mc -u` as a workaround.

The ext4 images generated for RT-Thread disable the host `mke2fs` `64bit` and
`metadata_csum` features because the bundled lwext4 backend does not accept
them. Rebuild the rootfs image after changing image-generation tools instead
of reusing an older image. The RISC-V QEMU launcher uses `mon:stdio`; run it
from a terminal so tmux can receive the terminal's reported size.

## Find the failing command

Use:

```sh
./smart-build build <target> --verbose
```

Each task also writes a dedicated log below `build/<machine>/logs/`. Error
prefixes such as `CONFIG`, `SCHEMA`, `PACKAGE`, `TOOLCHAIN`, and `BUILD`
identify the subsystem that rejected the operation. Verbose kernel builds show
the complete compiler and linker commands through RT-Thread's `scons --verbose`
mode.
