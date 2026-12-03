[English](creating-board.md) | **中文**

# 添加板卡支持

板级元数据分为三层，每层都是数据；新增板卡、芯片或工具链都不需要修改
`src/smart_build/`。

```text
toolchains/<triple>.yaml     # 每套交叉工具链一份，由板卡和芯片共用
chips/<chip>/                # 可选，同一 SoC 的所有板卡共用
  chip.yaml
  kernel-overlay/            # 可选，先于板卡 overlay 应用
  ...                        # chip.yaml 中路径引用的文件
boards/<machine>/
  Kconfig                    # 由 board.yaml 生成，不得手改
  board.yaml
  defconfig
  kernel_defconfig           # 也可以来自芯片目录
  kernel-overlay/            # 可选
```

每个机器使用一个小写、连字符命名的目录，其名称必须与配置的 `MACHINE` 值
一致。

## 添加板卡描述

示例：

```yaml
schema_version: 1
kind: board
name: qemu-example
title: QEMU example        # 可选的菜单显示名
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

# 可选的自定义设备树。省略此段时使用 QEMU 自动 DTB。
devicetree:
  source: devicetree/virt.dts
  include_dirs:
    - devicetree/include
```

必填字段包括 `arch`、`bsp`、`kernel_defconfig` 和 `toolchain`。`arch` 必须是
`src/smart_build/arches.py` 中登记的架构（`aarch64`、`arm`、`riscv64`）之一。
声明 `qemu` 段时必须同时提供 `binary`、`profile` 和 `machine`，缺项会被拒绝；
`qemu.cpu` 为可选字段。`kernel_defconfig` 必须是包含在板卡目录内的相对路径。

`qemu.role` 决定 QEMU 与该板卡的关系：

- `native`（默认）：板卡没有物理目标，QEMU 就是它的运行载体。`build all`
  会生成 QEMU 启动脚本，`qemu-smoke` 是常规检查方式。
- `emulation`：板卡的真实目标是硬件，`qemu` 段只是用于 SoC 仿真的附加能力。
  `build all` 不会为这类板卡生成 QEMU 任务，硬件镜像不依赖模拟器。
  显式请求 `qemu-script` 或 `qemu-smoke` 时仍然可用；缺少模拟器二进制时，
  `doctor` 只给出提示性检查结果。

物理板卡也可以完全省略 `qemu`，此时该板卡不提供任何 QEMU 目标。

`bsp` 值指定 `rt-thread/bsp` 下的目录。

## 工具链目录

`toolchain` 通常是 `toolchains/` 下某个文件的名称。该文件是 `kind: toolchain`
描述，其 `toolchain` 段包含 `package`、`version`、`target`、`prefix`、可选的
`loader` 以及 `versions`。目标三元组相同的板卡和芯片引用同一个文件，因此新的
工具链版本只需添加一次。板卡仍可内联声明字段相同的 `toolchain` 映射。

工具链软件包必须提供所声明的编译器前缀，目标三元组必须属于板卡的 `arch`。
旧条目可以不声明 `toolchain.versions`；新增条目可以指定软件包名称和
经过校验的 HTTPS `source`（URL、归档文件名和 SHA-256）。没有 `source` 的条目
需要由 Env SDK 安装，或通过 `TOOLCHAIN_PATH` 提供。
没有可验证下载源的板卡工具链必须由 Env SDK 安装，或通过 `TOOLCHAIN_PATH` 提供；
板卡元数据不会隐式扫描厂商 SDK 目录。

可选的 `devicetree.source` 必须是板卡目录内已存在的 `.dts` 或 `.dtb`。DTS 会由
宿主机 `cpp` 预处理并由 `dtc` 编译；DTB 会先校验再复制到机器镜像目录。
`include_dirs` 也必须位于板卡目录内。所选 QEMU virt 启动脚本默认使用自定义
DTB；冒烟测试时可以选择 QEMU 自动 DTB 或另一个显式 DTB。可选的
`qemu.bootargs` 字符串可以替换 profile 的默认内核命令行。

## 芯片层

共用同一 SoC 的板卡设置 `chip: <chip>`，继承 `chips/<chip>/chip.yaml` 中除身份
字段（`schema_version`、`kind`、`name`、`title`、`version`）以外的全部字段，
板卡只声明差异部分。映射按键逐层合并，因此板卡可以只覆盖
`sdcard_image.layout` 的某个偏移而保留其余值；列表和标量整体替换。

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
  firmware: {...}       # 板级 SPL/U-Boot/OpenSBI 组件
```

相对路径（`kernel_defconfig`、`devicetree`、`sdcard_image.firmware`）先在
板卡目录查找，再到芯片目录查找，且不能离开这两个目录。内核 overlay 先应用
芯片目录、再应用板卡目录，因此板卡中相同相对路径的文件会替换芯片中的文件。

## Kconfig 由工具生成

`boards/Kconfig` 与 `boards/<machine>/Kconfig` 由 smart-build 从 `board.yaml`
生成（机器选项、工具链选项、菜单显示名全部来自板级元数据），文件头带有
不得手改的标记，并会在 `menuconfig` 入口自动刷新；切勿手工编辑。板特有配置项
（如果后端确实需要）由板卡的 SD 卡镜像后端提供，而不是手写
Kconfig。当前 K230 后端只使用板卡元数据，不提供配置项。

## 添加默认配置

`defconfig` 包含机器、根文件系统、镜像和工具链选择等 smart-build 默认值。
内核准备期间，`kernel_defconfig` 会被复制到所选 RT-Thread BSP 配置中。

使用已安装 Env 软件包索引提供的符号，在 `kernel_defconfig` 中选择
RT-Thread 内核软件包及其版本。例如，通过 `PKG_USING_LWEXT4` 及其版本选项
启用 ext4 支持。内核构建期间，smart-build 会根据 Env `pkgs.json` 对可构建
目录进行同步，在 warning 提示后删除未登记目录，并运行 Env
`pkgs --force-update`。

可选的 `kernel-overlay/` 按照相对于 RT-Thread BSP 的路径组织，并在内核源码
准备期间应用。overlay 内容应仅限此机器需要的文件。overlay 不得写入
`packages/` 下；对 Env 管理软件包的更改应进入软件包上游，或由板卡选择相应的
软件包版本。

## 实现 QEMU 支持

`qemu.profile` 引用 `src/smart_build/domains/qemu.py` 中 `QEMU_PROFILES`
数据表的一个条目。复用已有 profile 不需要改代码，但只有新板卡的内核镜像、
设备、存储接口、控制台和命令行均与该 profile 匹配时才适合复用。否则，需要
先在表中新增一条 profile 记录，`qemu-script` 和 `qemu-smoke` 才能工作。
profile 记录声明内存、machine 参数、默认 CPU 与 CPU 选项、额外参数、rootfs
挂接方式、网络与附加设备，以及是否支持设备树覆盖；命令生成逻辑中不存在按
profile 名称区分的分支。

只声明 profile 名称并不够，该 profile 还必须存在于数据表中。板卡如果指向
未实现的 profile，会被视为不具备可用的 QEMU 支持；`qemu-script` 和
`qemu-smoke` 会明确报告这一点，而不会让硬件构建失败。

## SD 卡镜像支持

从 SD 卡启动的物理板卡可声明 `sdcard_image` 段：`type` 选择一个内置镜像后端
（目前是 `k230`，注册于 `src/smart_build/domains/sdcard.py`），其余字段由该
后端定义并校验。K230 板卡需要声明板级 `firmware` 组件（`boot_prefix`、`spl`、
`uboot`、`env`、`opensbi`）的相对路径和 SHA-256、OpenSBI payload 偏移以及固定
的 `layout` 布局偏移；K230 布局继承自 `chips/k230/chip.yaml`，固件在 `boards/k230/board.yaml` 中声明。后端会校验这些输入，
并在 smart-build 内完成 K230/U-Boot 封装。kernel 和 rootfs 仍作为通用构建产物，
后续同家族板卡只需替换板级固件和设备树输入。新的芯片家族
新增一个 `chips/<chip>/` 目录；只有当其启动镜像格式是新的时才需要代码：在
`src/smart_build/domains/` 下新增一个后端模块，并在 `domains/sdcard.py` 的注册表
加一行。该家族的板卡随后保持纯声明式。

## 验证板卡

```sh
./smart-build doctor --machine <machine>
./smart-build build kernel --machine <machine>
./smart-build build all --machine <machine>
./smart-build qemu-smoke --machine <machine>
python -m pytest
```

确认 QEMU 能够进入 RT-Thread Smart shell，并检查完整日志中的驱动、挂载或
网络错误。`qemu-smoke` 只检查启动标记，不能证明服务或软件包已初始化。
与板卡无关的行为由宿主侧 pytest 覆盖，跨板卡行为由
`tests/qemu/package_smoke.py` 中的运行检查覆盖，它会在多个 virt 板卡上执行
同一组用例。

没有 QEMU 元数据的物理板卡不执行 `qemu-smoke`，应改用板卡文档规定的串口或
启动介质检查。使用 `emulation` 角色的板卡在主流程中同理：以硬件验证为准，
`qemu-smoke` 只作为可选补充。
