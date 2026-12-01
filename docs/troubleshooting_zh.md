[English](troubleshooting.md) | **中文**

# 故障排查

## 找不到工具链

运行 `./smart-build toolchain list --machine <machine>` 查看所有兼容版本及其状态。
工具链会从配置的 `TOOLCHAIN_PATH`、Env SDK 的
`~/.env/tools/scripts/packages` 和仓库的 `downloads/toolchains/` 缓存中查找。
缺少可下载版本时，运行
`./smart-build toolchain install --machine <machine> --version <version> --yes`。
在 `PATH` 中设置任意编译器不能替代声明的工具链。对于
`k230`，请确认 Env SDK 软件包
`~/.env/tools/scripts/packages/riscv64-linux-musleabi-gcc-latest` 存在，或使用
`TOOLCHAIN_PATH` 指向等价的工具链根目录。

## 动态可执行文件无法启动

检查 `build/<machine>/staging/rootfs-minimal/lib/`，确认所选工具链的 loader、
`libc.so`、`libgcc_s.so.1` 以及所需的 `libatomic.so.1` 或 `libstdc++.so.6` 均已
存在。对于软件包共享库，还要确认未版本化、SONAME 和版本化 `.so` 文件都列在
`install.libraries` 中，并出现在 rootfs manifest 中。修改板卡 loader 或软件包
元数据后应重新构建。动态 ELF 的 `RPATH` 或 `RUNPATH` 中也不应出现构建机路径。

## K230 启动组件或校验失败

K230 镜像阶段从 `boards/k230/firmware/` 读取板级启动组件，并在打包前校验
SHA-256。运行 `./smart-build doctor --machine k230` 检查组件集合。如果校验失败，
请恢复匹配的板级文件，或在确认固件版本变更后同步更新板级元数据。本阶段不使用
K230 SDK 检出目录、SDK 脚本或 `K230_SDK_ROOT` 配置。

生成的 `k230-sdcard.img` 是整盘镜像，必须写入整块 TF/SD 设备。
K230D 内核要求 ext4 根文件系统位于 16 MiB 处的第一个 MBR 分区 `sd0p0`；
RT-Thread 的分区设备编号从 0 开始。
如果挂载失败，请确认写入的是整盘镜像而不是镜像中的单个文件，并检查启动日志中
是否存在 SDIO 或 `sd0p0` 注册错误。

## 缺少 RT-Thread BSP

检查仓库根目录的 `rt-thread` 路径是否存在，并确认其中包含
`bsp/<board.yaml 中的 bsp 值>`。支持使用指向本地 RT-Thread 源码树的符号
链接。

## 内核软件包更新失败

运行 `./smart-build doctor --machine <machine>`，确认 `env-pkgs` 和
`env-package-index` 均通过。内核软件包由
`boards/<machine>/kernel_defconfig` 选择，并通过以下命令安装：

```sh
cd rt-thread/bsp/<bsp>
~/.env/tools/scripts/pkgs --force-update
```

检查 `build/<machine>/logs/kernel-packages.log`、BSP 下的
`packages/pkgs_error.json`、网络访问情况，以及所选版本是否存在于已安装的
Env 软件包索引中。使用 `smart-build configure kernel` 可以选择其他软件包
版本。关于已删除软件包目录的 warning 表示该目录包含 `SConscript`，但未在
`pkgs.json` 中登记。

## 软件包下载失败

下载的归档文件缓存在 `downloads/` 下。检查网络与代理设置、`package.yaml`
中的 URL 以及声明的 SHA256。只删除受影响的无效归档文件，或者使用
`./smart-build download-clean` 删除整个下载缓存。

当前软件包下载器在直接下载失败后，可能通过 `127.0.0.1:10808` 的本地代理
重试。目前还没有 CLI 离线开关。

## 镜像格式尚未实现

在 `menuconfig` 中选择 ext4。配置中虽然提供 FAT 和 romfs，但当前镜像执行器
无法创建这些格式。

## 目标报告未知任务

先确认目标与当前配置的根文件系统一致。例如，`full-rootfs` 要求选择完整根
文件系统。部分不支持的目标与配置组合目前会产生偏内部实现风格的错误；对于
当前选择，应使用 `build rootfs`。

## 任务被意外跳过

使用 `./smart-build clean` 删除所选机器的构建目录后重试。当前缓存决定是否
命中时，会检查输出是否存在，但不会校验已保存的内容校验和。

## QEMU 冒烟测试通过但子系统失败

查看 `build/<machine>/logs/qemu-smoke.log`。当前通过条件接受已知的 RT-Thread
横幅或 shell 标记，不会将每个驱动、挂载或网络错误都视为冒烟测试失败。

## tmux 启动后退出且没有 TUI

RT-Thread 上的 tmux 依赖 POSIX socket、AF_UNIX、terminal 层以及已挂载的 PTY 文件
系统。在 `qemu-virt-aarch64`、`qemu-virt-riscv64` 和 K230 上，检查 `/dev/pts` 是否
存在，并确认启动日志中出现 `ptyfs` 挂载成功。该挂载来自板卡的
`kernel-overlay/applications/mnt.c`；只启用 `CONFIG_RT_USING_DFS_PTYFS` 却没有该
overlay 的板卡无法创建 tmux pane。板卡的 kernel defconfig 还必须包含
`CONFIG_RT_USING_POSIX_SOCKET=y` 和 `CONFIG_RT_USING_AF_UNIX=y`。
tmux 软件包已在 RT-Thread 无法通过 `realpath()` 解析目录时，回退到检查目录本身；
重新构建软件包后直接执行默认的 `tmux`，不需要用 `tmux -S` 绕过问题。

如果错误是 `socketpair failed`，请重新构建启用 POSIX socket 和 AF_UNIX 的内核；
如果错误是 `fork failed`，先修复 `/dev/pts` 挂载。

轮换或缩放 pane 时某个 pane 的 shell 退出属于内核问题，而不是 tmux 配置问题：
进程级信号投递必须丢弃处置为“忽略”的信号（SIGWINCH 默认被忽略），而不是将它们
入队，否则阻塞中的 `read()` 会以 `EINTR` 中止。判断 `qemu-virt-aarch64` 的 pane
退出是否为 smart-build 回归前，先在 `qemu-virt-riscv64` 上验证 `TM-06`。写入 K230 SD 卡镜像前，应先在
`qemu-virt-aarch64` 和 `qemu-virt-riscv64` 上完成这两项验证。

## 大块读取返回 ENOMEM

用户态系统调用通过一个按请求长度分配的内核中转缓冲区搬移数据，因此单次数兆字节
的 `read()` 需要同样大小的连续内核堆内存；内核堆碎片化后，即使内存充足也会返回
`ENOMEM`。缓冲区可能很大时请按固定大小分块读取（64 KiB 是合适的选择），终端测试
探针和 tmux 都采用这种方式。已在 `qemu-virt-aarch64` 上确认：该内核堆使用
memheap，解包数千个文件后，4 MiB 的单次读取开始失败。

不要在内核里直接把请求长度截断：静默的短读会破坏那些假定一次 `read()` 能取回完整
协议消息的程序；加上该上限后 tmux 在 attach 时会触发 fault。分块大小应由应用决定。

## mc 启动后没有输出

RISC-V 的 mc 软件包将 subshell 支持编译为可选项，因为默认 subshell 会创建第二个 PTY，
可能在 RT-Thread 上阻塞。直接执行普通的 `mc` 会在不启动该 subshell 的情况下进入文件管理器；
修改后请重新构建软件包和 rootfs，不要只用 `mc -u` 绕过问题。

smart-build 生成的 ext4 镜像会关闭 host `mke2fs` 默认的 `64bit` 和
`metadata_csum` 特性，因为内置的 lwext4 后端不接受这两个特性。更换镜像生成工具后，
请重新构建 rootfs 镜像，不要复用旧镜像。RISC-V QEMU 启动脚本使用 `mon:stdio`；
请从终端运行脚本，以便 tmux 获取终端报告的窗口尺寸。

## 查找失败的命令

使用：

```sh
./smart-build build <target> --verbose
```

每个任务还会在 `build/<machine>/logs/` 下写入独立日志。`CONFIG`、`SCHEMA`、
`PACKAGE`、`TOOLCHAIN` 和 `BUILD` 等错误前缀用于标识拒绝该操作的子系统。
内核详细构建会通过 RT-Thread 的 `scons --verbose` 模式显示完整的编译器和
链接器命令。
