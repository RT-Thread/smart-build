[English](README.md) | **中文**

# smart-build 文档

本目录包含面向用户和扩展开发者的公开文档，描述当前源码树中已经提供的行为。

无语言后缀的英文文件为默认版本，中文翻译使用 `_zh.md` 后缀。每个页面均提供
对应语言版本的链接。

## 使用 smart-build

- [独立终端集成测试](testing/tui-runtime_zh.md)：UART 输入、VT 快照、文件断言、
  覆盖状态与当前限制。

- [入门指南](getting-started_zh.md)
- [配置说明](configuration_zh.md)
- [命令参考](commands_zh.md)
- [故障排查](troubleshooting_zh.md)
- [兼容性与当前限制](compatibility_zh.md)

配置说明同时介绍工具链版本选择与下载、工作区菜单和按目标配置，包括独立 RT-Thread SCons 包的
native Kconfig 配置入口。
命令参考介绍任务开始前的规划进度、详细任务输出和 RT-Thread 内核详细构建。

支持的板卡说明介绍 AArch64 和 RISC-V virt 板卡默认使用的 QEMU 设备树；命令
参考介绍自定义 DTS/DTB 转换、QEMU DTB 导出和启动时设备树选择。
这两个 virt 内核还会通过 `/proc/device-tree` 只读导出已解析的 OFW 树。

增量构建会校验输出内容，并恢复缓存的执行结果元数据。兼容性说明记录缓存格式
变更、准备目录的例外规则，以及构建 manifest 中的原始文件校验字段。

命令参考同时说明可选的 Buildroot 软件包导入流程。Buildroot 只用于选择软件包，
导入后的软件包使用 smart-build 元数据，并在普通构建时下载上游源码。永不导入名单会
阻止 C 库、Linux 内核相关包、依赖 RT-Thread Smart 不具备的内核特性的软件包，
以及已经手工删除的导入包再次进入仓库。

完整 rootfs 组装以 BusyBox 基础文件系统开始。显式选择的软件包可以替换指向该
基础文件系统 `/bin/busybox` 的 applet 链接；其他已有符号链接和冲突文件仍会报错。

仓库内的 BusyBox 配置遵循 `qemu-virt-riscv64` 与 K230 共用的 RT-Smart 能力下限。
依赖 Linux 虚拟终端、内核模块、namespace、swap/loop 设备、inotify、硬件 ioctl
或 Linux 身份切换的 applet 已关闭，也不会创建对应符号链接。支持的命令仍使用
BusyBox applet 符号链接。

在 `qemu-virt-riscv64` 上，选择 tmux 的 rootfs profile 启动后可以进入交互式
tmux pane。PTY 前置条件和运行时检查见[故障排查](troubleshooting_zh.md)。
tmux 的 `pipe2` 兼容实现仅在目标 musl 为 1.2.5 或更早版本时启用。
普通 tmux 会话不会写入调试日志文件。
[命令参考](commands_zh.md)说明 BusyBox、tmux、mc（含 mcedit）和 QuickJS 的
外部 QEMU 运行时测试；用例保存在各自的软件包目录下，每次运行使用临时 rootfs
副本。

## 扩展 smart-build

- [使用软件包](packages/using-packages_zh.md)
- [添加软件包](packages/creating-package_zh.md)
- [软件包描述文件参考](packages/package-yaml_zh.md)
- [后端与 target 扩展契约](extending-backends_zh.md)
- [支持的板卡](boards/supported-boards_zh.md)
- [添加板卡支持](boards/creating-board_zh.md)
- [根文件系统支持](rootfs/rootfs-options_zh.md)
- [添加根文件系统类型](rootfs/creating-rootfs_zh.md)
- [产品 Profile 提案](profiles/profile-proposals_zh.md)
- [常用嵌入式开源软件包待更新清单](profiles/embedded-open-source-packages_zh.md)

支持的板卡指南也包含物理 K230 目标。该目标使用 Env SDK RISC-V 工具链构建
内核，并挂载 SD 卡中的 ext4 配置 rootfs；板卡 defconfig 默认使用不带应用
软件包的 `basic` BusyBox rootfs，切换为 `full` 或 `minimal` 后，动态或 mixed
构建还会安装匹配 soft-float ABI 的 musl/GCC 运行库及软件包声明的全部共享库变体；内核同时启用 procfs 和 AF_UNIX
本地 socket 以支持 POSIX IPC，文件系统初始化阶段会挂载 `/proc`，BusyBox
`mount` 可以读取挂载表；`/dev/shm` 的 tmpfs 挂载由 BusyBox `rcS` 负责；当前
不提供 QEMU 冒烟配置。K230D 的 time CSR 频率配置为 25 MHz，OS tick 为 1 kHz；
MSH 仍然开启，因此交互式 `tshell` 启动时出现 `msh />` 是正常现象。这是
RT-Thread 内核 shell 提示符，不是 rootfs 挂载或网络错误。LWP init 调试倒计时
已关闭，rootfs init 脚本同时会启动 BusyBox `ash`。
当 lwIP 和 netdev 同时启用时，RT-Thread Smart 还会通过
`RT_LWIP_USING_LOOPBACK` 默认启用通用 IPv4 回环接口 `lo`；该接口提供
`127.0.0.1` 本地网络，但不提供外部以太网连接能力。

K230 镜像打包使用 `boards/k230/firmware/` 中带固定 SHA-256 的板级启动组件，
smart-build 在仓库内将这些组件与通用 kernel、rootfs 产物组合完成 K230 专用镜像
封装；不需要 K230 SDK 检出目录或厂商镜像脚本。

独立脚本 `scripts/run-k230-qemu.sh` 可以使用外部 `~/qemu-k230` 尝试启动 K230
内核与 rootfs 产物。当前 QEMU 机型不能进入 RT-Thread shell，也不能挂载
ext4 rootfs；具体限制见[板卡指南](boards/supported-boards_zh.md)。

需求、内部架构、实施计划、评审记录和内部自动化指令不属于本公开文档的内容。
