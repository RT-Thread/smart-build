[English](rootfs-options.md) | **中文**

# 根文件系统支持

smart-build 当前定义了四种 rootfs 选项。

| 选项 | 构建模式 | 软件包 | 镜像 |
| --- | --- | --- | --- |
| `minimal` | static、dynamic、mixed | `hello` | `minirootfs.img` |
| `basic` | static | BusyBox | `busybox-rootfs.img` |
| `full` | static、dynamic、mixed | profile 或手动选择 | `rootfs.img` |
| `none` | 无 | 无 | 无 |

完整 rootfs 的 profile 如下：

- `base`：hello 和 zlib。
- `devel`：hello、zlib 和 MicroPython。
- `full`：`rootfs/full/rootfs.yaml` 当前包含的所有软件包描述。

软件包依赖和 `selects` 关系可能会添加 profile 列表之外的软件包。

`k230` 板卡默认使用不带应用软件包的 `basic` BusyBox 根文件系统。需要应用
软件包时，可切换为 `full` 或 `minimal`。

## RT-Smart 上的 BusyBox

BusyBox 基础文件系统仍为支持的命令安装 applet 符号链接。默认配置会删除依赖
Linux 虚拟终端、内核模块、namespace、swap/loop 设备、inotify、硬件 ioctl 或
Linux 身份切换的 applet，避免把目标 RT-Smart 内核无法执行的命令链接放入 rootfs。

## 动态运行库文件

对于 `dynamic` 和 `mixed` 构建，rootfs 暂存阶段会保留软件包声明的全部共享库
文件，包括未版本化的 `.so`、SONAME `.so.N` 和版本化的 `.so.N.M` 文件。同时
会将所选工具链的 musl loader 和运行库安装到 `/lib`：`libc.so`、
`libgcc_s.so.1`、可用时的 `libatomic.so.1` 和 `libstdc++.so.6`。头文件和静态
`.a` 文件属于开发文件，不会进入 rootfs。

## 镜像格式

ext4 是唯一已经实现的镜像创建后端。FAT 和 romfs 会显示在 Kconfig 中，但在
实际镜像构建期间会失败。所有当前板卡均应使用 ext4。

镜像创建和内核文件系统支持相互独立。smart-build 使用宿主机工具创建 rootfs
镜像；RT-Thread 内核的 ext4 支持则来自内核 menuconfig 中选择并由 Env 安装的
lwext4 软件包。

可扩展 ext4 镜像会在暂存 rootfs 需要更多空间时，扩展到配置的最小值以上。
固定大小镜像无法容纳暂存文件时会构建失败。

## 禁用 rootfs 模式

`ROOTFS=none` 会禁用 rootfs 和镜像组装任务。仅构建内核的行为尚未在所有
QEMU 命令中完全一致，因此使用此模式进行冒烟测试前，应检查生成的脚本。
