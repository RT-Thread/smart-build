[English](supported-boards.md) | **中文**

# 支持的板卡

当前源码树包含三个 QEMU 板卡和一个物理 K230 板卡。

| 机器 | 架构 | BSP 目录 | 工具链软件包 | QEMU 程序 |
| --- | --- | --- | --- | --- |
| `qemu-virt-aarch64` | AArch64 | `qemu-virt64-aarch64` | `aarch64-linux-musleabi-gcc-latest` | `qemu-system-aarch64` |
| `qemu-virt-riscv64` | RISC-V 64 | `qemu-virt64-riscv` | `riscv64-linux-musleabi-gcc-latest` | `qemu-system-riscv64` |
| `qemu-vexpress-a9` | Arm | `qemu-vexpress-a9` | `arm-linux-musleabi-gcc-stable` | `qemu-system-arm` |
| `k230` | RISC-V 64 | `k230` | `riscv64-linux-musleabi-gcc-latest` | 无 |

构建机器前，先运行环境检查：

```sh
./smart-build doctor --machine qemu-virt-aarch64
```

三个板卡均默认使用 16 MB、可扩展的 ext4 根文件系统。其工具链软件包名称为
env sdk 软件包标识符；随着本地 env sdk 安装发生变化，它们可能解析为不同的
具体工具链版本。

K230 板卡是 K230/K230D 的统一机器定义，可用于正点原子 CanMV ATK-DNK230D
开发板。`boards/k230/board.yaml` 设置 `chip: k230`，从
`chips/k230/chip.yaml` 继承 BSP、工具链、内核 overlay 和 SD 卡布局，板卡本身
只声明启动固件。它使用 Env SDK 的
`riscv64-linux-musleabi-` GCC 12.2.0 工具链构建 RT-Thread Smart
`bsp/k230` 内核；未设置 `TOOLCHAIN_PATH` 时，默认使用
`~/.env/tools/scripts/packages/riscv64-linux-musleabi-gcc-latest`。板卡 defconfig
选择 `basic` BusyBox rootfs 和静态模式，默认不构建额外的应用软件包。如切换为
`full` 或 `minimal`，动态或 mixed 构建使用相同的 soft-float 用户态 ABI，并将
musl loader、libc、GCC 运行库以及软件包声明的全部 `.so` 变体安装到 rootfs。

该板卡的 `build all` 以 SD 卡打包阶段收尾，在
`build/k230/images/` 下写出整盘镜像
`k230-sdcard.img`，以及 `.img.gz`、`.sha256` 和 `.manifest.txt`。
该阶段校验 `boards/k230/firmware/` 中的板级启动组件，然后使用内置 K230 后端
组合 SPL、U-Boot、环境区、OpenSBI、kernel 和 rootfs 产物。不需要 K230 SDK
检出目录、SDK 脚本或额外下载固件。

镜像必须写入整块 TF/SD 设备，而不是拷贝进某个文件系统。根文件系统位于
16 MiB 处的 ext4 分区。板卡内核 defconfig 启用 lwext4，选择 BSP 的 ext4
rootfs 模式，并在启动时将第一个 MBR 分区 `sd0p0` 挂载到 `/`。RT-Thread 块设备
分区名使用从 0 开始的分区编号。内核启用 procfs 和 AF_UNIX 本地 socket
以支持 RT-Thread Smart POSIX IPC，并在文件系统初始化阶段挂载 `/proc`；
`/dev/shm` 由 BusyBox `rcS` 挂载。time CSR 频率为 25 MHz，OS tick 为 1 kHz；
MSH 仍然开启，因此交互式 `tshell` 启动时出现 `msh />` 是正常现象。这是
RT-Thread 内核 shell 提示符，不是 rootfs 挂载或网络错误。LWP init 调试倒计时
已关闭，rootfs init 脚本同时会启动 BusyBox `ash`。

当前 K230 BSP 没有物理以太网驱动。RT-Thread 通用 lwIP port 会注册名为 `lo` 的
IPv4 回环接口，因此 BusyBox `ifconfig` 和本地 IPv4 socket 可以正常工作，但这
不表示设备具备外部网络连接能力。内核配置项 `RT_LWIP_USING_LOOPBACK` 用于启用
该接口；当 RT-Thread Smart 同时启用 lwIP 和 netdev 时，它默认开启。

该板卡没有 QEMU profile，因此不能使用 `qemu-script` 或 `qemu-smoke`。
LCD、display、HDMI、VO 和 DSI 不在此板卡条目的范围内。

外部支持 K230 的 QEMU 构建（`-M k230` 机型不在上游 QEMU 中）可以通过
QEMU 的直接内核加载方式装入构建出的 `rtthread.bin`，但目前无法进入
RT-Thread shell。在已测试的 QEMU 11.1.50 K230 机型中，OpenSBI 可以进入
RT-Thread，内核随后在 `rt_hw_mem_setup_early` 因 `pv_offset` 未对齐而断言：
QEMU 将内核直接装入 `0x08200000`，K230D BSP 则按物理起始地址 `0x00020000`
链接。该机型也没有 SDHCI 总线，用 `-initrd` 装入的 ext4 镜像不是块设备，
无法满足内核对 `sd0p0` 根分区的挂载需求。请使用 SD 卡镜像和真实硬件验证
启动与 rootfs 运行。如果将来新增 K230 的 QEMU profile，该板卡应以
`qemu.role: emulation` 声明，使这项附加能力不进入硬件构建流程。

QEMU 板卡的内核 defconfig 会启用 RT-Thread lwext4 软件包并选择 `latest`，
当前解析到 v2.2 发布版本。通过 `smart-build configure kernel` 可以更改版本；
Env 会在下一次内核构建时安装所选版本。

QEMU 支持取决于具体 profile。在板卡描述中填写任意 QEMU 值，并不会自动添加
新的 QEMU 命令 profile；smart-build 中也必须实现该 profile。`virt-aarch64` 和
`virt-riscv64` 会通过 virtio-blk 挂载根文件系统，并在内核命令行中设置
`root=vda0`（AArch64 使用 `ttyAMA0`，RISC-V 使用 `ttyS0`）。

两个 virt 板卡的内核 defconfig 均启用 `RT_USING_DM` 和 `RT_USING_OFW`，
并关闭 `RT_USING_BUILTIN_FDT`。默认情况下 QEMU 在启动时传入包含内核命令行的
DTB，无需单独编译 DTS 或指定 `-dtb`。板卡也可以通过可选的
`devicetree.source` 编译或部署自定义 DTB。串口、中断控制器和 virtio-mmio 驱动通过
设备树发现设备。RISC-V 板卡使用统一 RISC-V 移植层
（`RT_USING_RISCV_NEW_COMMON`）、8250 串口驱动和 SiFive PLIC；命令行设置
`earlycon=sbi`，并通过 `cma=8M coherent_pool=2M` 预留 DMA 内存。
QEMU CPU 关闭 Sv48/Sv57，以匹配 Smart 内核的 Sv39 虚拟地址布局，
virtio-mmio 使用现代传输模式。驱动模型根据启动参数挂载 rootfs 并挂载
procfs；板级 overlay 在 rootfs 可用后挂载 `/dev/pts`。
vexpress-a9 板卡保留现有的非 OFW 配置。

两个 virt 内核配置还启用了 `RT_USING_DFS_PROCFS_OFW`。已解析的设备树通过
`/proc/device-tree` 只读访问：节点对应目录，属性文件返回设备树原始字节。
