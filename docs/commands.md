**English** | [中文](commands_zh.md)

# Command reference

All commands are run from the repository root. Use `./smart-build <command>
--help` for the arguments accepted by the current version.

## Global option

```text
--machine <name>    select the target machine
```

The global option must appear before the subcommand. Several subcommands also
accept their own `--machine` option after the subcommand.

## Environment checks

```sh
./smart-build doctor [--machine MACHINE]
```

Checks host tools, QEMU, the RT-Thread BSP, the env sdk toolchain, and writable
build locations needed by the selected machine.

QEMU is checked only for machines that declare a QEMU profile. Physical boards
such as `k230` omit that check.

## Toolchains

```sh
./smart-build toolchain list [--machine MACHINE]
./smart-build toolchain install [--machine MACHINE] [--version VERSION] [--yes]
```

`list` shows board-compatible versions, the selected version, and whether each
one is found in Env SDK or `downloads/toolchains/`. `install` downloads only a
board-declared HTTPS archive, verifies its SHA-256, and installs it under
`downloads/toolchains/<package>-<version>`. `--yes` is required in non-interactive shells.

## Configuration

```sh
./smart-build menuconfig [--machine MACHINE]
./smart-build configure TARGET [--machine MACHINE]
```

`menuconfig` exposes a `Cross toolchain` menu for the selected machine, where
the toolchain version and optional `TOOLCHAIN_PATH` are saved. The interface
does not download files; a missing downloadable toolchain is confirmed by an
interactive build or installed explicitly with `toolchain install` above.

`TARGET` for `configure` is `kernel`, `busybox`, `bootloader`, or
`package:<name>`. Support depends on the selected board or package metadata.
Packages using `build.rtthread_scons` with native Kconfig expose their RT-Thread
package options through this command; downloads still occur during `build`.

## Buildroot package import

With a Buildroot checkout at `buildroot/`, configure package selection with:

```sh
./smart-build buildroot menuconfig [--machine MACHINE]
```

If `buildroot/` is missing, the command asks whether to clone the latest
Buildroot repository from GitHub. After confirmation it performs a shallow
clone into the repository root and continues directly into menuconfig. A
non-interactive invocation or a declined prompt does not clone anything.

Import the selected target packages with:

```sh
./smart-build buildroot import [--machine MACHINE] [--config PATH]
./smart-build buildroot import --check
./smart-build buildroot import --package NAME
```

The importer is deliberately best effort. Existing smart-build packages are
skipped, unsupported packages are reported as failures, and later packages are
still attempted. A nonzero exit status means at least one package failed.
Successful imports create `package.yaml`, `Kconfig`, `sbuild.py`, and
`import.yaml` under `packages/<name>/`; they do not copy upstream sources into
the package directory. `import.yaml` records the origin as a repository-relative
path under the fixed `buildroot/` checkout, for example `buildroot/package/iperf3`. The generated source metadata retains the Buildroot
archive URL, so smart-build downloads the archive during the normal package
build and verifies it when a hash is available. Imported packages are not
cross-compiled during import. Their Kconfig is generated from package metadata
the same way as other smart-build packages; it does not carry a Buildroot label.

Names listed in `packages/.imports/never-import.yaml` are never imported.
That list includes C library implementations, Linux kernel surfaces,
packages that need kernel features RT-Thread Smart does not provide
(eBPF, KVM, seccomp, ptrace, RDMA, V4L2, audio, UEFI), and packages that
were imported and then removed by hand. The importer also refreshes
`packages/Kconfig` from current package metadata so leftover `source`
lines for deleted packages do not remain.

Package symbols already owned by smart-build are restored as selected after the
Buildroot menuconfig command. The ownership registry is stored under
`packages/.imports/buildroot-ownership.yaml`.

## Build

```sh
./smart-build build [TARGET] [--machine MACHINE] [--jobs N] [--dry-run] [--verbose]
```

Common targets are:

| Target | Result |
| --- | --- |
| `all` | Selected kernel, packages, rootfs, image aggregation, and QEMU script |
| `kernel` | Env kernel packages followed by the RT-Thread Smart kernel |
| `rootfs` | Rootfs selected by the current configuration |
| `minirootfs` | Minimal rootfs image |
| `busybox-rootfs` | BusyBox rootfs image |
| `full-rootfs` | Full package rootfs when selected |
| `package:<name>` | One package and its resolved dependencies |
| `qemu-script` | QEMU launch script |
| `devicetree` | Configured custom DTB or QEMU-generated DTB |
| `sdcard` | Flashable SD-card image for boards that declare an `sdcard_image` layout |

For `k230`, `all` builds the common kernel and selected rootfs, verifies the
board-owned SPL, U-Boot, environment, and OpenSBI inputs under
`boards/k230/firmware/`, then packages them with the in-tree K230 image backend into
`images/k230-sdcard.img` (plus `.img.gz`, `.sha256`, and
`.manifest.txt`). No K230 SDK checkout, SDK script, or separate firmware download
is required. The ext4 rootfs is placed in the first MBR partition,
registered by RT-Thread as `sd0p0`, and mounted at `/`
by the K230 kernel; see [Configuration](configuration.md). The board has no
QEMU profile, so `qemu-script` and `qemu-smoke` are not supported for this
machine.

Before any build task starts, `build` analyzes the selected machine, toolchain,
packages, and task graph. Interactive terminals show a live `plan:` progress
bar while package metadata is scanned and package tasks are created.
Redirected output prints each planning phase as a line. Planning finishes with
`plan: ready N tasks`.

Without `--verbose`, interactive terminals then show a colored progress bar and
print completed task statuses above it. Successful and skipped tasks use the
form `build: [2/12] toolchain:check: success` without a log path. Redirected
output uses plain status lines without ANSI control sequences. Failed tasks
still report their log path.

`--verbose` prints each planning item, mirrors task logs to the terminal, and
prints each task's domain, action, working directory, dependencies, inputs,
outputs, cache policy, and log path. RT-Thread kernel compilation uses `scons --verbose` in this mode,
exposing the complete compiler and linker commands. `--jobs` is currently
honored by only part of the build pipeline. `--dry-run` uses placeholder tasks
and must not be treated as an exact representation of every real task graph.
Package-target previews include resolved dependencies and backend task topology.

An individual `app:<name>` or `package:<name>` target does not plan an unrelated
kernel build. A package backend can still explicitly depend on RT-Thread source.
An explicitly requested host-only package builds its host artifacts without an IPKG.
Missing or ambiguous package dependencies fail during planning. Manifest host-tool
collection is informational and does not require unrelated tools; `doctor` retains
the full environment checks. See [compatibility](compatibility.md) for cache
validation, restored result metadata, and checksum fields.

Kernel builds include a `kernel:packages:update` task. It runs
`~/.env/tools/scripts/pkgs --force-update` from the selected BSP before
`kernel:build`. It warns and removes unrecorded buildable package directories,
then records the installed versions and removed paths in the manifest.

## Task graph

```sh
./smart-build graph [--machine MACHINE]
```

Prints task identifiers, run classes, dependencies, and outputs. The current
graph command uses the placeholder planner.

## QEMU smoke check

```sh
./smart-build qemu-smoke [--machine MACHINE] [--timeout SECONDS] \
  [--rootfs-image minirootfs.img|busybox-rootfs.img|rootfs.img] \
  [--dtb FILE|--auto-dtb] [--append TEXT]
```

The selected image must already exist. The command writes a QEMU smoke log
below the machine build directory.

`qemu-smoke` is a deliberately thin check: it looks for the boot markers and
fails on known kernel fault markers. It does not verify that services or
packages initialized, so use the host-side pytest suite and the cross-board
runtime checks in `tests/qemu/package_smoke.py` for behavior. Boards with
`qemu.role: emulation` may run `qemu-smoke` as an optional extra, but their
hardware images do not depend on it and `build all` does not generate QEMU
tasks for them.

Virt machines use the DTB generated by QEMU by default. A board may declare a
board-relative `devicetree.source` in `board.yaml` (`.dts` or `.dtb`) and
optional board-relative `devicetree.include_dirs`. A DTS source is preprocessed
with `cpp` and compiled with `dtc` into `build/<machine>/images/devicetree.dtb`;
an input DTB is validated and copied there. The generated launcher uses that
custom DTB by default. Use `--auto-dtb` or `--dtb FILE` to select the runtime
tree, and `--append TEXT` to replace the kernel command line:

```sh
./smart-build build devicetree --machine qemu-virt-aarch64
./smart-build devicetree dump --machine qemu-virt-aarch64 -o qemu.dtb
./smart-build devicetree decompile --machine qemu-virt-aarch64 \
  build/qemu-virt-aarch64/images/qemu.dtb -o qemu.dts
./smart-build qemu-smoke --machine qemu-virt-aarch64 --auto-dtb
./smart-build qemu-smoke --machine qemu-virt-aarch64 --dtb /path/to/tree.dtb \
  --append 'console=ttyAMA0 root=vda0 rootfstype=ext rootwait rw'
```

`devicetree dump` captures the actual QEMU virt machine tree. Conversion
commands write only to the selected machine's `images/` directory; their logs
are under `build/<machine>/logs/`. `dtc` is required for DTS compilation or
DTB decompilation, but not for automatic QEMU DTB execution.

After building a RISC-V rootfs that includes `tmux`, `mc`, and `quickjs`, install the
host-side `pexpect` dependency and run the external runtime checks:

```sh
python -m pip install pexpect
python tests/qemu/package_smoke.py --machine qemu-virt-riscv64
python tests/qemu/package_smoke.py --list
python tests/qemu/package_smoke.py --package mc
python tests/qemu/package_smoke.py --package busybox --package quickjs
python tests/qemu/package_smoke.py --case mc/editor-save-and-reopen
```

These runtime checks are the cross-board layer: the same cases are expected to
pass on both `qemu-virt-riscv64` and `qemu-virt-aarch64`, which is what
demonstrates that the checked behavior is architecture-independent. Run the
suite for each virt board you build before treating a result as final.

The shared QEMU serial driver is in `tests/qemu/package_smoke.py`. Runtime
cases live in `packages/<package>/tests/runtime.py` for `busybox`, `tmux`, `mc`,
and `quickjs`; mc includes mcedit. `--package` and `--case` can be repeated.
The checks verify command exit status, BusyBox shell/file/pipeline operations
and mounts, tmux sessions/windows/pane I/O and detach, mc's file-manager screen,
mcedit saving and reopening a file, and QuickJS expressions, JSON, BigInt,
promises, modules, file I/O, and error exit status. They need
`build/<machine>/images/rootfs.img` and the generated QEMU launcher. The
complete console log is written to `build/<machine>/logs/package-smoke.log`
by default; use `--log PATH` to choose another location. Each run boots a temporary
copy of the rootfs and removes it after QEMU exits, leaving the built image unchanged.

## Cleaning

```sh
./smart-build clean
./smart-build distclean
./smart-build download-clean
```

`download-clean` also removes installed and cached toolchains below `downloads/`.

Machine selection for these commands is currently available through the global
option, for example `./smart-build --machine qemu-virt-riscv64 clean`.
