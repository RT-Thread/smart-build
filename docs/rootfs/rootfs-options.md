**English** | [中文](rootfs-options_zh.md)

# Root filesystem support

smart-build currently defines four rootfs selections.

| Selection | Build modes | Packages | Image |
| --- | --- | --- | --- |
| `minimal` | static, dynamic, mixed | `hello` | `minirootfs.img` |
| `basic` | static | BusyBox | `busybox-rootfs.img` |
| `full` | static, dynamic, mixed | profile or manual selection | `rootfs.img` |
| `none` | none | none | none |

The full rootfs profiles are:

- `base`: hello and zlib.
- `devel`: hello, zlib, and MicroPython.
- `full`: all package descriptions currently included by `rootfs/full/rootfs.yaml`.

Package dependencies and `selects` relations can add packages beyond the list
shown by a profile.

The `k230` board defaults to the `basic` BusyBox rootfs without application
packages. Switch it to `full` or `minimal` when application packages are
needed.

## BusyBox on RT-Smart

The BusyBox base keeps applet symlink installation for supported commands. Its
default configuration removes applets that require Linux virtual consoles,
kernel modules, namespaces, swap/loop devices, inotify, hardware ioctls, or
Linux identity switching. This avoids shipping command links whose kernel
operation is unavailable on the RT-Smart targets.

## Dynamic runtime files

For `dynamic` and `mixed` builds, rootfs staging keeps every declared shared
library file, including unversioned `.so`, SONAME `.so.N`, and versioned
`.so.N.M` files. It also installs the selected toolchain's musl loader and
runtime libraries under `/lib`: `libc.so`, `libgcc_s.so.1`, optional
`libatomic.so.1`, and `libstdc++.so.6`. Headers and static `.a` files remain
development files and are excluded from the rootfs.

## Image formats

ext4 is the only implemented image creation backend. FAT and romfs are visible
in Kconfig but fail during a real image build. Use ext4 for all current boards.

Image creation and kernel filesystem support are separate. smart-build creates
the rootfs image with host tools, while the RT-Thread kernel gets ext4 support
from the lwext4 package selected in kernel menuconfig and installed by Env.

An expandable ext4 image grows beyond its configured minimum when the staged
rootfs needs more space. A fixed image fails when its configured size cannot
contain the staged files.

## Rootfs disabled mode

`ROOTFS=none` disables rootfs and image assembly tasks. Kernel-only behavior is
not yet consistent across every QEMU command, so inspect the generated script
before using this mode for a smoke test.
