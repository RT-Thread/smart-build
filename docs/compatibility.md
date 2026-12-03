**English** | [中文](compatibility_zh.md)

# Compatibility and current limitations

This page records user-visible limits in the current source tree.

## Installation model

smart-build currently expects to run from its source repository. An editable
Python installation works, but a standalone wheel does not include or discover
the repository's boards, packages, rootfs descriptions, and launcher layout.

## Build planning

`build --dry-run` and `graph` do not execute tasks or require an installed
toolchain. Package-target previews resolve the same package dependencies and
use the selected backend's topology description. Other previews remain
high-level placeholders, especially rootfs composition. Neither command's text
output is a stable automation API, and a preview does not validate host tools
or demonstrate that source trees are buildable.

## Parallel jobs

The scheduler executes tasks serially. `--jobs` is passed to BusyBox, while
several package scripts select their own CPU-based job count. The option does
not currently impose a build-wide concurrency limit.

## Rootfs images

Only ext4 image creation is implemented. FAT and romfs are not buildable even
though the Kconfig interface exposes them.

`ROOTFS=none` and target-specific rootfs commands do not have consistent QEMU
behavior in all combinations.

## Package options

Package option values are selected and recorded, but generic and Python
backends do not consistently consume them. Treat each option as package-specific
until its build implementation demonstrates the resulting artifact change.

## Cache and manifest

The versioned cache validates declared inputs, referenced input symlink content,
recipe implementations (including executor call defaults), dependency result
metadata, and output fingerprints. Directory outputs also record what their
nested symlinks refer to, so corrupting a referent outside the directory forces
a rebuild. Run provenance such as `reused` or BusyBox's `download`/`local`
source is kept out of signatures: it describes how the run obtained an input,
not which bytes the artifact was built from. BusyBox build fingerprints the
reference `conf/def_config` instead of the generated `source/.config`, which
`make oldconfig` rewrites during the build. Output modifications cause a rebuild
by default. BusyBox preparation explicitly uses existence-only output validation
because compilation mutates its working tree; this exception does not apply to
compiled artifacts. Cache policies marked `never` always execute. Old formats
are ignored and rebuilt automatically.

Before a retry starts, its previous success record is removed. Successful records
and manifests are published atomically; failed or incomplete tasks do not publish
success stamps. Tasks that change their own declared inputs run successfully but
do not publish a cache record for that invocation. A cache hit restores the original execution metadata, including
architecture checks. This is not a hermetic-build guarantee: undeclared inputs,
moving upstream sources, and concurrent builds sharing a BSP remain limitations.

The build manifest uses a `.yaml` filename but contains JSON. It records host
absolute paths and can be large when task inputs contain directories.

In generic filesystem records, legacy `sha256`, `checksum`, `output_checksums`, and `checksums` fields retain
their filesystem-fingerprint semantics, which include file mode and type. They
are not raw file SHA256 values. `content_sha256`, `output_content_checksums`,
`content_checksums`, and `host_tool_content_checksums` expose raw SHA256 for
regular files. New consumers should use these explicit content fields. Domain
sections retain their existing names; other task metadata is stored under
`extensions[section][task_id]` and cannot overwrite reserved manifest fields.

## Source revisions

Userspace package release archives normally use SHA256. BusyBox currently uses
MD5, and automatic RT-Thread source checkout uses a moving branch. Preserve
local source revisions when reproducing an older build.

RT-Thread kernel package versions come from the board kernel defconfig and the
installed Env package index. Stable versions are reproducible only while their
index entry and upstream archive remain available. Selecting `latest` follows
the package index's moving source and can access the network on every update.

## QEMU smoke scope

The smoke check detects broad boot markers. It does not prove that every
filesystem, network service, driver, or packaged application initialized
successfully. Inspect logs and run target-specific checks for release testing.

## Device trees

QEMU virt boards use QEMU's automatic DTB unless `devicetree.source` is set in
the board description. Custom DTS files require host `cpp` and `dtc`; custom
DTB files do not require conversion tools. The custom tree must describe the
same machine devices, memory, interrupt controller, and console expected by
the selected RT-Thread BSP. smart-build does not merge arbitrary overlays or
embed a DTB into the kernel image.

## BusyBox RT-Smart profile

The repository BusyBox configuration is shared by the RT-Smart machines and
uses the `qemu-virt-riscv64`/K230 capability floor. Linux virtual-console,
kernel-module, namespace, swap/loop, inotify, hardware-ioctl, and identity
switching applets are disabled, so their symlinks are absent from the rootfs.
This is a default configuration boundary; enabling one of these applets again
requires adding the corresponding kernel capability and runtime validation.
