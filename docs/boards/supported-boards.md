**English** | [中文](supported-boards_zh.md)

# Supported boards

The current source tree contains three QEMU boards and one physical K230 board.

| Machine | Architecture | BSP directory | Toolchain package | QEMU binary |
| --- | --- | --- | --- | --- |
| `qemu-virt-aarch64` | AArch64 | `qemu-virt64-aarch64` | `aarch64-linux-musleabi-gcc-latest` | `qemu-system-aarch64` |
| `qemu-virt-riscv64` | RISC-V 64 | `qemu-virt64-riscv` | `riscv64-linux-musleabi-gcc-latest` | `qemu-system-riscv64` |
| `qemu-vexpress-a9` | Arm | `qemu-vexpress-a9` | `arm-linux-musleabi-gcc-stable` | `qemu-system-arm` |
| `k230` | RISC-V 64 | `k230` | `riscv64-linux-musleabi-gcc-latest` | none |

Run the environment check for a machine before building it:

```sh
./smart-build doctor --machine qemu-virt-aarch64
```

All three boards default to a 16 MB expandable ext4 root filesystem. Their
toolchain package names are env sdk package identifiers and may resolve to
different concrete toolchain revisions as the local env sdk installation
changes.

The K230 board is the common machine definition for K230 and K230D boards,
including the 正点原子 CanMV ATK-DNK230D board. `boards/k230/board.yaml` sets
`chip: k230` and inherits the BSP, toolchain, kernel overlay and SD-card layout
from `chips/k230/chip.yaml`; the board itself declares its boot firmware. It builds
the RT-Thread Smart `bsp/k230` kernel with the Env SDK
`riscv64-linux-musleabi-` GCC 12.2.0 toolchain, unless `TOOLCHAIN_PATH` is set. Its
board defconfig selects the `basic` BusyBox rootfs in static mode and builds no
additional application packages by default. If you switch it to `full` or
`minimal`, dynamic or mixed builds use the same soft-float userspace ABI and
include the musl loader, libc, GCC runtime libraries, and every declared
package `.so` variant in the rootfs.

`build all` for this board ends with an SD-card packaging stage that writes a
whole-device image to `build/k230/images/`:
`k230-sdcard.img` plus `.img.gz`, `.sha256`, and `.manifest.txt`.
The stage verifies the board-owned components in `boards/k230/firmware/` and
uses the in-tree K230 backend to combine the SPL, U-Boot, environment, OpenSBI,
kernel, and rootfs artifacts. No K230 SDK checkout, SDK script, or separate
firmware download is required.

The image is written to the whole TF/SD device, not copied into a filesystem.
The configured root filesystem is placed in an ext4 partition at 16 MiB. The board
kernel defconfig enables lwext4, selects the BSP ext4 rootfs mode, and mounts
the first MBR partition as `sd0p0` at `/` during startup. RT-Thread block
partition names use a zero-based partition index. Procfs and AF_UNIX local
sockets are enabled for RT-Thread Smart POSIX IPC; `/proc` is mounted during
filesystem initialization, and BusyBox `rcS` mounts `/dev/shm`. The time CSR is
25 MHz with a 1 kHz OS tick. MSH remains enabled, so its normal interactive
`tshell` startup may print `msh />`. This is the RT-Thread kernel shell prompt,
not a rootfs mount or network error. The LWP init debug countdown is disabled;
BusyBox `ash` is also started by the rootfs init script.

The current K230 BSP has no physical Ethernet driver. The common RT-Thread lwIP
port registers an IPv4 loopback interface named `lo`, so BusyBox `ifconfig` and
local IPv4 sockets work without claiming external network connectivity. The
`RT_LWIP_USING_LOOPBACK` kernel option enables this interface; it defaults to
enabled for RT-Thread Smart when lwIP and netdev are enabled.

This board has no QEMU profile, so `qemu-script` and `qemu-smoke` are not
available for it. LCD, display, HDMI, VO, and DSI support are outside this
board entry's scope.

An external K230-capable QEMU build (the `-M k230` machine is not part of
upstream QEMU) can load the built `rtthread.bin` through QEMU's direct kernel
loader, but it does not currently reach an RT-Thread shell. On the tested
QEMU 11.1.50 K230 model, OpenSBI reaches RT-Thread and the kernel then stops in
`rt_hw_mem_setup_early` with a `pv_offset` alignment assertion: direct boot
loads the kernel at `0x08200000`, while the K230D BSP links it for a physical
start at `0x00020000`. This QEMU model also has no SDHCI bus, so an ext4 image
loaded with `-initrd` is not a block device and cannot satisfy the kernel's
`sd0p0` rootfs mount. Use the SD-card image and real hardware to verify boot
and rootfs operation. If a future K230 QEMU profile is added, the board would
declare it with `qemu.role: emulation` so the add-on never becomes part of the
hardware build.

The QEMU boards' kernel defconfigs enable the RT-Thread lwext4 package and select `latest`,
which currently resolves to the v2.2 release. Change the version through
`smart-build configure kernel`; Env installs the selected version during the
next kernel build.

QEMU support is profile-specific. A board description containing arbitrary
QEMU values does not automatically add a new QEMU command profile; the profile
must also be implemented by smart-build. The `virt-aarch64` and
`virt-riscv64` profiles pass a root filesystem on virtio-blk and set
`root=vda0` in the kernel command line (`ttyAMA0` on AArch64, `ttyS0` on
RISC-V).

Both virt boards enable `RT_USING_DM` and `RT_USING_OFW` in their kernel
defconfigs and leave `RT_USING_BUILTIN_FDT` disabled. By default QEMU supplies
the DTB at boot, including the kernel command line; no separate DTS
compilation or `-dtb` argument is needed. An optional board `devicetree.source`
can instead compile or stage a custom DTB. Serial, interrupt-controller and virtio-mmio drivers
discover devices through this tree. The RISC-V board uses the unified RISC-V
port (`RT_USING_RISCV_NEW_COMMON`), the 8250 serial driver and SiFive PLIC;
its command line selects `earlycon=sbi` and reserves DMA memory with
`cma=8M coherent_pool=2M`. Its QEMU CPU disables Sv48/Sv57 to match the Smart
kernel's Sv39 virtual address layout, and virtio-mmio uses modern transport.
The driver model mounts the rootfs from the boot arguments and mounts
procfs; the board overlay mounts `/dev/pts` after the rootfs is available.
The vexpress-a9 board retains its existing non-OFW configuration.

Both virt kernel defconfigs also enable `RT_USING_DFS_PROCFS_OFW`. The parsed
tree is available read-only at `/proc/device-tree`; directories represent OFW
nodes and property files return their raw device-tree bytes.
