[English](README.md) | **中文**

# smart-build

smart-build 是面向 RT-Thread Smart 的独立构建系统。它提供统一的命令行界面，
用于机器配置、软件包选择、内核与根文件系统构建、增量任务执行、构建清单生成
以及 QEMU 冒烟测试。

本项目从源码树运行。构建产物、下载的归档文件、工具链以及 RT-Thread 源码树
均不纳入版本控制。

## 支持的机器

| 机器 | 架构 | RT-Thread BSP | QEMU 配置 |
| --- | --- | --- | --- |
| `qemu-virt-aarch64` | AArch64 | `qemu-virt64-aarch64` | `virt-aarch64` |
| `qemu-virt-riscv64` | RISC-V 64 | `qemu-virt64-riscv` | `virt-riscv64` |
| `qemu-vexpress-a9` | Arm | `qemu-vexpress-a9` | `vexpress-a9` |
| `k230` | RISC-V 64 | `k230` | 物理开发板 |

AArch64 和 RISC-V virt 板卡默认启用设备模型和 OFW，使用 QEMU 传入的设备树，
而不是内置 DTB。

目前已实现的根文件系统镜像格式为 ext4。FAT 和 romfs 会显示在配置界面中，
但尚不能构建。

## 环境要求

- Python 3.10 或更高版本。
- Env SDK、自定义 `TOOLCHAIN_PATH` 或仓库 `downloads/toolchains/` 缓存中存在
  兼容工具链。缺少可下载版本时可使用 `smart-build toolchain install` 安装。
- K230D 使用 Env SDK 的 `riscv64-linux-musleabi-gcc-latest` 工具链，也可以通过
  `TOOLCHAIN_PATH` 指定。
- K230 板卡的已校验启动组件位于 `boards/k230/firmware/`；SD 卡镜像阶段不需要
  检出 K230 SDK、厂商脚本或额外下载固件。
- `~/.env/tools/scripts` 下存在 RT-Thread Env 软件包脚本，并且
  `~/.env/packages/packages` 下存在软件包索引。
- 仓库根目录的 `rt-thread` 路径指向 RT-Thread 源码树，通常使用符号链接。
- 已安装 `smart-build doctor` 所报告的宿主机构建工具。
- 进行冒烟测试时，已安装所选板卡声明的 QEMU 系统程序（板卡提供 QEMU
  profile 时）。

以可编辑模式安装 Python 软件包：

```sh
python -m pip install -e .
```

## 快速开始

```sh
./smart-build doctor
./smart-build toolchain list
./smart-build menuconfig
./smart-build build all
./smart-build qemu-smoke
```

无需修改工作区配置即可选择其他机器：

```sh
./smart-build --machine qemu-virt-riscv64 doctor
./smart-build build kernel --machine qemu-virt-riscv64
./smart-build --machine k230 doctor
./smart-build build kernel --machine k230
./smart-build build all --machine k230
```

构建 K230 内核和 rootfs 后，可用 `./scripts/run-k230-qemu.sh` 调用
`~/qemu-k230` 中的 QEMU 尝试启动；其他安装位置可通过 `QEMU_K230_DIR`
指定。此脚本独立于 `qemu-smoke`。当前 K230 QEMU 机型没有 SDHCI 控制器，
通过 `-initrd` 装入内存的 ext4 镜像不会成为内核所需的 `sd0p0` 根分区。
K230D 固件的物理装载地址也与 QEMU 直接启动地址不同；实际启动限制见
[板卡指南](docs/boards/supported-boards_zh.md)。

使用已选择 tmux 的 RISC-V rootfs profile 时，可运行
`build/qemu-virt-riscv64/run_qemu_nographic.sh rootfs.img`，并在 `/ #`
提示符下执行 `tmux` 检查交互式 pane。`qemu-smoke` 只检查启动，不验证 tmux。
tmux 构建仅对目标 musl 1.2.5 及更早版本启用 `pipe2` 兼容实现；
musl 1.2.6 及更新版本使用 libc 自身的实现。
普通 tmux 会话不会生成调试日志文件；需要调试时可显式使用 `tmux -v`。
构建包含 tmux、mc 和 QuickJS 的 RISC-V rootfs 后，可运行外部软件包测试
`python tests/qemu/package_smoke.py`，覆盖 BusyBox shell 与文件操作、tmux
会话与 pane、mc 浏览、mcedit 保存及 QuickJS 脚本与模块。测试使用临时 rootfs
副本。用例选择与前置条件见[命令参考](docs/commands_zh.md)。

对于 K230 板卡，`build all` 会将板卡自带的 SPL、U-Boot、环境区、OpenSBI
组件，与通用内核和根文件系统交给内置 K230 镜像后端打包为
`build/k230/images/k230-sdcard.img`。
板卡 defconfig 默认使用 `basic`（仅 BusyBox）rootfs，不构建额外的应用软件包；
需要 mc、tmux 等应用时可切换为 `full` 或 `minimal`。
不需要设置 K230 专用的 menuconfig 配置项。该镜像是整盘镜像，必须写入整块
TF/SD 设备。
当前配置的 rootfs 位于 16 MiB 处的 ext4 分区；K230D 内核启用 lwext4，并将
`sd0p0` 挂载到 `/`。动态或 mixed rootfs 会把匹配 soft-float ABI 的 musl
loader、libc、GCC 运行库以及软件包声明的全部 `.so` 变体安装到 rootfs。
内核同时启用 procfs 和 AF_UNIX 本地 socket 以支持
RT-Thread Smart POSIX IPC，因此文件系统初始化阶段会挂载 `/proc`，BusyBox
`mount` 可以读取挂载表；`/dev/shm` 的 tmpfs 挂载由 BusyBox `rcS` 负责。
当 lwIP 和 netdev 同时启用时，RT-Thread Smart 还会通过
`RT_LWIP_USING_LOOPBACK` 默认启用通用 IPv4 回环接口 `lo`；该接口提供
`127.0.0.1` 本地网络，但不提供外部以太网连接能力。
K230D 的 time CSR 频率为 25 MHz，内核 OS tick 为 1 kHz。内核 FinSH/MSH 和
MSH 仍然开启，因此交互式 `tshell` 启动时出现 `msh />` 是正常现象。这是
RT-Thread 内核 shell 提示符，不是 rootfs 挂载或网络错误。LWP init 调试倒计时
已关闭；rootfs init 脚本也会启动 BusyBox `ash`，两者可能同时使用串口控制台。

构建结果写入 `build/<machine>/`，下载的源码归档和已安装工具链保存在
`downloads/` 下。

如果仓库根目录存在 `buildroot/`，可以通过 `buildroot menuconfig` 选择软件包；如果
目录不存在，`buildroot menuconfig` 会询问是否先浅克隆最新 Buildroot 仓库。然后再
使用 `buildroot import` 将其尽力转换为独立的 smart-build 软件包。已有软件包会
跳过，单个软件包失败不会阻止后续导入。导入后的 source 元数据保留上游网络 URL，
源码只在后续 smart-build 构建时下载；导入成功表示元数据已生成，不表示交叉编译
已经验证。

编译内核前，smart-build 会将内核 defconfig 同步到 RT-Thread BSP，并运行
`~/.env/tools/scripts/pkgs --force-update`。内核软件包及其版本由 RT-Thread
内核配置选择，而不是由 smart-build 软件包元数据选择。未登记但会参与内核
构建的软件包目录会在 warning 提示后被删除。

## 常用命令

独立的[终端集成测试](docs/testing/tui-runtime_zh.md)提供 tmux/MC 的 UART 键鼠输入、
VT 屏幕证据和精确文件校验。使用 `python tests/runtime/run.py --list` 查看实现覆盖；
列入清单不表示已经实现或验证。

```sh
./smart-build --help
./smart-build doctor
./smart-build toolchain list
./smart-build toolchain install --yes
./smart-build menuconfig
./smart-build configure kernel
./smart-build configure package:curl
./smart-build configure package:webclient
./smart-build buildroot menuconfig
./smart-build buildroot import
./smart-build build all
./smart-build build kernel
./smart-build build kernel --verbose
./smart-build build rootfs
./smart-build build devicetree
./smart-build graph
./smart-build qemu-smoke
./smart-build clean
./smart-build download-clean
```

QEMU virt 机器默认使用自动设备树。板卡可通过 `devicetree.source` 配置 `.dts`
或 `.dtb`；smart-build 会预处理并编译 DTS、校验 DTB，并提供
`devicetree dump` 与 `devicetree decompile`。启动脚本和 `qemu-smoke` 支持
`--auto-dtb`、`--dtb FILE` 和 `--append TEXT`。
AArch64 和 RISC-V virt 内核还会在 `/proc/device-tree` 只读导出当前 OFW 树；
属性文件保留设备树中的原始字节。

`webclient` 等使用 native Kconfig 的独立 RT-Thread SCons 包，可以通过软件包
configure 命令进入其 RT-Thread 软件包配置界面。

`build` 在执行任务前会先分析机器、工具链、已选软件包和任务图。交互式终端会
显示实时的 `plan:` 进度条，用于软件包元数据加载；重定向输出则逐阶段打印规划
过程。规划结束时输出 `plan: ready N tasks`。随后普通构建会在交互式终端显示
彩色进度条，并在进度条上方报告已完成任务，例如
`build: [2/12] toolchain:check: skipped`。重定向输出时使用相同的状态格式，但不
包含颜色和终端控制符。成功和跳过的任务不显示日志路径或日志正文。
`build --verbose` 会将规划条目、任务上下文、任务日志和日志路径输出到终端。
目标包含 RT-Thread 内核时，smart-build 会使用 `scons --verbose` 执行编译，以
显示完整的编译器和链接器命令。

`build --dry-run` 目前输出占位任务计划。它可用于总体预览，但不能保证与实际
构建中的每项任务完全一致。

增量构建会校验输入与实现签名、依赖任务的结果元数据及输出内容。失败重试会撤销
旧成功记录，缓存命中时会恢复 manifest 中的执行结果；旧缓存格式自动触发重建。
准备目录的例外规则以及文件系统指纹与原始 SHA256 的区别见
[兼容性说明](docs/compatibility_zh.md)。软件包依赖必须存在，provider 必须无歧义。
后端和 target 的接入方式见[扩展契约](docs/extending-backends_zh.md)。

完整 rootfs 组装以 BusyBox 基础文件系统开始。显式选择的软件包可以替换指向该
基础文件系统 `/bin/busybox` 的 applet 链接；其他已有符号链接和冲突文件仍会报错。

仓库内的 BusyBox 默认配置按 `qemu-virt-riscv64` 与 K230 共用的 RT-Smart 能力下限
进行裁剪。Linux 虚拟终端、内核模块、namespace、swap/loop、inotify、硬件 ioctl
和 Linux 身份管理相关 applet 已关闭，因此不会安装这些 applet 的符号链接。支持的
命令仍使用 `CONFIG_INSTALL_APPLET_SYMLINKS` 安装。

## 文档

- [入门指南](docs/getting-started_zh.md)
- [配置说明](docs/configuration_zh.md)
- [命令参考](docs/commands_zh.md)
- [使用软件包](docs/packages/using-packages_zh.md)
- [添加软件包](docs/packages/creating-package_zh.md)
- [软件包描述文件参考](docs/packages/package-yaml_zh.md)
- [支持的板卡](docs/boards/supported-boards_zh.md)
- [添加板卡支持](docs/boards/creating-board_zh.md)
- [根文件系统支持](docs/rootfs/rootfs-options_zh.md)
- [添加根文件系统类型](docs/rootfs/creating-rootfs_zh.md)
- [故障排查](docs/troubleshooting_zh.md)
- [兼容性与当前限制](docs/compatibility_zh.md)
- [贡献指南](CONTRIBUTING_zh.md)

## 许可证

本仓库尚未为项目选择许可证。在面向第三方广泛分发前，必须先添加许可证。
