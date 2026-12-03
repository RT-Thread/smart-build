**English** | [中文](creating-board_zh.md)

# Adding board support

Board metadata has three layers. Each layer is data; adding a board, a chip
or a toolchain does not change `src/smart_build/`.

```text
toolchains/<triple>.yaml     # one per cross toolchain, shared by boards and chips
chips/<chip>/                # optional, shared by every board on that SoC
  chip.yaml
  kernel-overlay/            # optional, applied before the board overlay
  ...                        # any file a chip.yaml path refers to
boards/<machine>/
  Kconfig                    # generated from board.yaml; do not edit by hand
  board.yaml
  defconfig
  kernel_defconfig           # may also come from the chip directory
  kernel-overlay/            # optional
```

A machine owns a lowercase, hyphenated directory whose name must equal the
configured `MACHINE` value.

## Add the board description

Example:

```yaml
schema_version: 1
kind: board
name: qemu-example
title: QEMU example        # optional menu display name
version: 0.1.0
arch: aarch64
bsp: qemu-example
kernel_defconfig: kernel_defconfig
toolchain: aarch64-linux-musleabi   # toolchains/aarch64-linux-musleabi.yaml
qemu:
  binary: qemu-system-aarch64
  profile: virt-aarch64
  machine: virt
  cpu: max

# Optional custom device tree. Omit this mapping to use QEMU's automatic DTB.
devicetree:
  source: devicetree/virt.dts
  include_dirs:
    - devicetree/include
```

Required fields are `arch`, `bsp`, `kernel_defconfig`, and `toolchain`.
`arch` must be one of the architectures in `src/smart_build/arches.py`
(`aarch64`, `arm`, `riscv64`). A QEMU block, when present, must provide all of
`binary`, `profile`, and `machine`; partial declarations are rejected.
`qemu.cpu` is optional. `kernel_defconfig` must be a relative path contained by
the board directory.

`qemu.role` selects how QEMU relates to the board:

- `native` (default): the board has no physical target and QEMU is how it runs.
  `build all` generates the QEMU launcher and `qemu-smoke` is the normal check.
- `emulation`: the board's real target is hardware, and the QEMU block is an
  optional add-on for SoC simulation. `build all` never emits QEMU tasks for
  such a board, so hardware images do not depend on the emulator. `qemu-script`
  and `qemu-smoke` remain available when requested explicitly, and a missing
  emulator binary is only reported as an informational check by `doctor`.

Physical boards may also omit `qemu` entirely, in which case no QEMU target is
available for them.

The `bsp` value names a directory below `rt-thread/bsp`.

## Toolchain catalog

`toolchain` is normally the name of a file in `toolchains/`. That file is a
`kind: toolchain` description whose `toolchain` mapping holds `package`,
`version`, `target`, `prefix`, optional `loader`, and `versions`. Every board
and chip with the same target triple references the same file, so a new
toolchain release is added once. A board may still declare an inline
`toolchain` mapping with the same fields.

The toolchain package must provide the declared compiler prefix. The target
triple must belong to the board's `arch`. `toolchain.versions` is optional for
legacy entries; each entry may provide a package name and a verified HTTPS
`source` (`url`, archive filename, and SHA-256). Entries without `source` are
installed by Env SDK or supplied through `TOOLCHAIN_PATH`.
Board toolchains without a verified download source must be installed by Env
SDK or supplied through `TOOLCHAIN_PATH`; board metadata does not scan vendor
SDK directories implicitly.

The optional `devicetree.source` must be an existing board-relative `.dts` or
`.dtb`. A DTS is preprocessed with host `cpp` and compiled with `dtc`; a DTB is
validated and copied to the machine image directory. `include_dirs` are also
board-relative. The selected QEMU virt launcher uses the custom DTB by default;
its command-line options can select QEMU's automatic DTB or another explicit
DTB at smoke-test time. An optional `qemu.bootargs` string replaces the
profile's default kernel command line.

## Chip layer

Boards that share a SoC set `chip: <chip>` and inherit every field of
`chips/<chip>/chip.yaml` except its identity fields (`schema_version`, `kind`,
`name`, `title`, `version`). The board then declares only what differs.
Mappings merge key by key, so a board can override one `sdcard_image.layout`
offset and keep the rest; lists and scalars are replaced.

```yaml
# chips/k230/chip.yaml
schema_version: 1
kind: chip
name: k230
version: 0.1.0
arch: riscv64
bsp: k230
kernel_defconfig: kernel_defconfig
toolchain: riscv64-linux-musleabi
sdcard_image:
  type: k230
  layout: {...}

# boards/k230/board.yaml
schema_version: 1
kind: board
name: k230
version: 0.1.0
chip: k230
sdcard_image:
  firmware: {...}       # board-specific SPL/U-Boot/OpenSBI components
```

Relative paths (`kernel_defconfig`, `devicetree`, `sdcard_image.firmware`)
are looked up in the board directory first and then in the chip directory;
they cannot leave either directory. Kernel overlays are applied chip first,
then board, so a board file replaces a chip file with the same relative path.

## Kconfig files are generated

`boards/Kconfig` and `boards/<machine>/Kconfig` are generated from
`board.yaml` by smart-build (the machine choice, toolchain choice, and the
menu display name all come from board metadata). They carry a do-not-edit
header and are refreshed automatically at `menuconfig` entry; never edit them
by hand. Board-specific config keys, when a backend needs them, are contributed
by the board's SD-card image backend, not by hand-written Kconfig. The current
K230 backend is metadata-only and contributes no config key.

## Add defaults

`defconfig` contains smart-build defaults such as machine, rootfs, image, and
toolchain selection. `kernel_defconfig` is copied into the selected RT-Thread
BSP configuration during kernel preparation.

Select RT-Thread kernel packages and their versions in `kernel_defconfig` using
the symbols provided by the installed Env package index. For example, ext4
support is enabled through `PKG_USING_LWEXT4` and its version choice. During a
kernel build, smart-build reconciles buildable directories against Env's
`pkgs.json`, removes unrecorded entries with a warning, and runs Env
`pkgs --force-update`.

An optional `kernel-overlay/` mirrors paths relative to the RT-Thread BSP and
is applied during kernel source preparation. Keep overlay contents limited to
files required by this machine. An overlay must not write below `packages/`;
changes to Env-managed packages belong in the package upstream or package
version selected by the board.

## Implement QEMU support

`qemu.profile` references an entry of the `QEMU_PROFILES` data table in
`src/smart_build/domains/qemu.py`. Reusing a supported profile needs no code
changes and is appropriate when the kernel image, devices, storage interface,
console, and command line all match the new board. Otherwise, add one new
profile record to the table before `qemu-script` and `qemu-smoke` can work.
A record declares memory, machine flags, default CPU and CPU options, extra
arguments, the rootfs attachment, network and extra devices, and whether the
machine supports device-tree overrides; the command builder has no
per-profile branches.

Declaring a profile name is not enough: the profile must also exist in the
table. A board that names an unimplemented profile is treated as having no
usable QEMU support, and `qemu-script` / `qemu-smoke` report that clearly
instead of failing during a hardware build.

## SD-card image support

Physical boards that boot from SD cards declare an `sdcard_image` section:
`type` selects an in-tree image backend (currently `k230`, registered in
`src/smart_build/domains/sdcard.py`); all remaining fields are defined and
validated by that backend. For K230 boards, declare the board-owned `firmware`
components (`boot_prefix`, `spl`, `uboot`, `env`, and `opensbi`) with relative
paths and SHA-256 values, the OpenSBI payload offset, and the fixed `layout`
offsets; the K230 layout is inherited from `chips/k230/chip.yaml` and the
firmware is declared in `boards/k230/board.yaml`. The backend
verifies these inputs and performs the required K230/U-Boot wrapping in
smart-build. Keep kernel and rootfs as normal shared build artifacts so future
board variants can change only board firmware and device-tree inputs. A new SoC
family adds a `chips/<chip>/` directory. It needs code only when its boot image
format is new: one backend module under `src/smart_build/domains/` and one
registry line in `domains/sdcard.py`. Boards of that family then stay
declarative.

## Verify the board

```sh
./smart-build doctor --machine <machine>
./smart-build build kernel --machine <machine>
./smart-build build all --machine <machine>
./smart-build qemu-smoke --machine <machine>
python -m pytest
```

Confirm that QEMU reaches the RT-Thread Smart shell and inspect the full log for
driver, mount, or network failures. `qemu-smoke` only checks boot markers; it
does not prove that services or packages initialized. Board-independent
behavior is covered by the host-side pytest suite, and cross-board behavior by
the runtime checks in `tests/qemu/package_smoke.py`, which run the same cases on
more than one virt board.

Physical boards without QEMU metadata skip `qemu-smoke` and use their documented
serial or boot-media checks. A board with the `emulation` role is in the same
position for its main flow: verify it on hardware, and treat `qemu-smoke` as an
optional extra.
