[English](commands.md) | **中文**

# 命令参考

所有命令均从仓库根目录运行。使用 `./smart-build <command> --help` 查看当前
版本接受的参数。

## 全局选项

```text
--machine <name>    选择目标机器
```

全局选项必须位于子命令之前。部分子命令也接受位于子命令之后的本地
`--machine` 选项。

## 环境检查

```sh
./smart-build doctor [--machine MACHINE]
```

检查所选机器需要的宿主机工具、QEMU、RT-Thread BSP、env sdk 工具链和可写
构建路径。

只有声明 QEMU profile 的机器才会检查 QEMU。`k230` 等物理
板卡不会执行这项检查。

## 工具链

```sh
./smart-build toolchain list [--machine MACHINE]
./smart-build toolchain install [--machine MACHINE] [--version VERSION] [--yes]
```

`list` 显示板卡兼容版本、当前选择，以及版本是否已在 Env SDK 或
`downloads/toolchains/` 中发现。`install` 只下载板卡声明的 HTTPS 归档，校验
SHA-256 后安装到 `downloads/toolchains/<package>-<version>`。非交互 shell 必须使用
`--yes`。

## 配置

```sh
./smart-build menuconfig [--machine MACHINE]
./smart-build configure TARGET [--machine MACHINE]
```

`menuconfig` 在所选机器的 `Cross toolchain` 菜单中选择工具链版本并编辑可选的
`TOOLCHAIN_PATH`。界面只保存配置；缺失工具链时由构建确认下载，或使用上面的
`toolchain install` 命令显式安装。

`configure` 的 `TARGET` 可以是 `kernel`、`busybox`、`bootloader` 或
`package:<name>`。是否支持取决于所选板卡或软件包的元数据。使用 native
Kconfig 的 `build.rtthread_scons` 包通过此命令提供 RT-Thread 软件包选项；在线
包下载仍在 `build` 阶段执行。

## Buildroot 软件包导入

当仓库根目录存在 `buildroot/` 时，可以使用 Buildroot 自己的配置界面选择软件包：

```sh
./smart-build buildroot menuconfig [--machine MACHINE]
```

如果根目录没有 `buildroot/`，命令会询问是否从 GitHub 克隆最新 Buildroot 仓库。
确认后使用浅克隆将仓库放到根目录，并自动继续进入 menuconfig。非交互执行或拒绝
确认时不会执行克隆。

导入当前选择的目标软件包：

```sh
./smart-build buildroot import [--machine MACHINE] [--config PATH]
./smart-build buildroot import --check
./smart-build buildroot import --package NAME
```

导入器是尽力而为的辅助工具。已有 smart-build 软件包会跳过；单个软件包失败不会
阻止后续软件包继续导入；最终存在失败项时命令返回非零状态。成功导入会在
`packages/<name>/` 下生成 `package.yaml`、`Kconfig`、`sbuild.py` 和 `import.yaml`，
不会把上游源码复制到软件包目录。`import.yaml` 用仓库相对路径记录来源，Buildroot
固定位于根目录 `buildroot/`，例如 `buildroot/package/iperf3`。生成的 source 元数据保留 Buildroot 的网络归档 URL，
后续执行普通 smart-build 构建时再下载；如果有 hash 则会校验。导入过程本身不执行
交叉编译验证。导入后的 Kconfig 按 smart-build 软件包元数据生成，与其它软件包相同，
不再带 Buildroot 标识。

`packages/.imports/never-import.yaml` 中的名字永远不会被导入。该名单包含 C 库实现、
Linux 内核相关包、依赖 RT-Thread Smart 不具备的内核特性（eBPF、KVM、seccomp、
ptrace、RDMA、V4L2、音频、UEFI）的软件包，以及曾经导入后又手工删除的软件包。
导入器还会按当前软件包元数据刷新 `packages/Kconfig`，因此已删除软件包的
`source` 残留不会留下。

已经由 smart-build 拥有的软件包符号会在 Buildroot menuconfig 返回后恢复为已选择，
ownership 映射保存在 `packages/.imports/buildroot-ownership.yaml`。

## 构建

```sh
./smart-build build [TARGET] [--machine MACHINE] [--jobs N] [--dry-run] [--verbose]
```

常用目标如下：

| 目标 | 结果 |
| --- | --- |
| `all` | 所选内核、软件包、根文件系统、镜像聚合及 QEMU 脚本 |
| `kernel` | Env 内核软件包及随后的 RT-Thread Smart 内核 |
| `rootfs` | 当前配置所选择的根文件系统 |
| `minirootfs` | 最小根文件系统镜像 |
| `busybox-rootfs` | BusyBox 根文件系统镜像 |
| `full-rootfs` | 选中时构建完整软件包根文件系统 |
| `package:<name>` | 单个软件包及其解析出的依赖 |
| `qemu-script` | QEMU 启动脚本 |
| `devicetree` | 配置的自定义 DTB 或 QEMU 生成的 DTB |
| `sdcard` | 为声明了 `sdcard_image` 布局的板卡生成可烧录 SD 卡镜像 |

对于 `k230`，`all` 会构建通用内核和所选 rootfs，校验
`boards/k230/firmware/` 下的 SPL、U-Boot、环境区和 OpenSBI 组件，然后由内置
K230 镜像后端打包为
`images/k230-sdcard.img`（以及 `.img.gz`、`.sha256` 和
`.manifest.txt`）。不需要 K230 SDK 检出目录、SDK 脚本或额外下载固件。ext4 rootfs
会放入第一个 MBR 分区，由 RT-Thread 注册为 `sd0p0`，并由
K230D 内核挂载到 `/`，详见
[配置](configuration_zh.md)。该板卡没有 QEMU profile，因此不支持 `qemu-script`
和 `qemu-smoke`。

在任何构建任务开始前，`build` 会分析所选机器、工具链、软件包和任务图。交互
式终端会在扫描软件包元数据和创建软件包任务时显示实时的 `plan:` 进度条。重
定向输出则将每个规划阶段打印为一行。规划结束时输出 `plan: ready N tasks`。

未使用 `--verbose` 时，交互式终端随后会显示彩色进度条，并在其上方输出已完成
任务的状态。成功和跳过的任务使用
`build: [2/12] toolchain:check: success` 格式，不显示日志路径。重定向输出时只
输出不含 ANSI 控制符的普通状态行；失败任务仍会显示日志路径。

`--verbose` 会打印每个规划条目，将任务日志同步输出到终端，并显示各任务的
构建域、动作、工作目录、依赖、输入、输出、缓存策略和日志路径。在该模式下，RT-Thread 内核
编译使用 `scons --verbose`，显示完整的编译器和链接器命令。`--jobs` 目前只在
部分构建流水线中生效。`--dry-run` 使用占位任务，不能将其视为真实任务图的
精确表示。

软件包目标预览包含解析后的依赖和后端任务拓扑。单独构建 `app:<name>` 或
`package:<name>` 不会规划无关内核；软件包后端仍可显式依赖 RT-Thread 源码。
显式构建 host-only 软件包时只生成其 host 产物，不组装 IPKG。
缺失或有歧义的软件包依赖在规划阶段报错。Manifest 的宿主机工具收集只用于记录，
不要求无关工具齐全；`doctor` 仍执行完整环境检查。缓存校验、结果元数据恢复和
校验字段的说明见[兼容性说明](compatibility_zh.md)。

内核构建包含 `kernel:packages:update` 任务。该任务会在 `kernel:build` 前，
从所选 BSP 运行 `~/.env/tools/scripts/pkgs --force-update`。它会在 warning
提示后删除未登记但会参与构建的软件包目录，并将已安装版本和删除路径记录到
manifest。

## 任务图

```sh
./smart-build graph [--machine MACHINE]
```

输出任务标识符、运行类别、依赖和输出。当前 `graph` 命令使用占位规划器。

## QEMU 冒烟测试

```sh
./smart-build qemu-smoke [--machine MACHINE] [--timeout SECONDS] \
  [--rootfs-image minirootfs.img|busybox-rootfs.img|rootfs.img] \
  [--dtb FILE|--auto-dtb] [--append TEXT]
```

所选镜像必须已经存在。该命令会在对应机器的构建目录下写入 QEMU 冒烟测试
日志。

`qemu-smoke` 是有意保持很薄的一层检查：只查找启动标记，并在出现已知内核故障
标记时失败。它不验证服务或软件包是否完成初始化，因此行为验证应使用宿主侧
pytest，以及 `tests/qemu/package_smoke.py` 中的跨板卡运行检查。使用
`qemu.role: emulation` 的板卡可以把 `qemu-smoke` 作为可选补充执行，但它们的
硬件镜像不依赖它，`build all` 也不会为它们生成 QEMU 任务。

virt 机器默认使用 QEMU 自动生成的 DTB。板卡可以在 `board.yaml` 中声明板卡目录
内的 `devicetree.source`（`.dts` 或 `.dtb`），并可选声明板卡目录内的
`devicetree.include_dirs`。DTS 会先由 `cpp` 预处理，再由 `dtc` 编译为
`build/<machine>/images/devicetree.dtb`；输入 DTB 会先校验再复制到该位置。
生成的启动脚本默认使用这个自定义 DTB。运行时可以用 `--auto-dtb` 或
`--dtb FILE` 选择设备树，用 `--append TEXT` 替换内核命令行：

```sh
./smart-build build devicetree --machine qemu-virt-aarch64
./smart-build devicetree dump --machine qemu-virt-aarch64 -o qemu.dtb
./smart-build devicetree decompile --machine qemu-virt-aarch64 \
  build/qemu-virt-aarch64/images/qemu.dtb -o qemu.dts
./smart-build qemu-smoke --machine qemu-virt-aarch64 --auto-dtb
./smart-build qemu-smoke --machine qemu-virt-aarch64 --dtb /path/to/tree.dtb \
  --append 'console=ttyAMA0 root=vda0 rootfstype=ext rootwait rw'
```

`devicetree dump` 会导出实际 QEMU virt 机器使用的设备树。转换命令只写入所选
机器的 `images/` 目录，日志位于 `build/<machine>/logs/`。自动设备树运行不需要
`dtc`，但 DTS 编译和 DTB 反编译需要安装 `dtc`。

构建包含 `tmux`、`mc` 和 `quickjs` 的 RISC-V rootfs 后，安装宿主机 `pexpect` 依赖，
再运行外部软件包测试：

```sh
python -m pip install pexpect
python tests/qemu/package_smoke.py --machine qemu-virt-riscv64
python tests/qemu/package_smoke.py --list
python tests/qemu/package_smoke.py --package mc
python tests/qemu/package_smoke.py --package busybox --package quickjs
python tests/qemu/package_smoke.py --case mc/editor-save-and-reopen
```

这些运行检查属于跨板卡层：同一组用例应在 `qemu-virt-riscv64` 和
`qemu-virt-aarch64` 上都通过，以此说明所检查的行为与架构无关。在把结果视为
最终结论前，应为每个已构建的 virt 板卡各运行一次。

共用的 QEMU 串口驱动位于 `tests/qemu/package_smoke.py`，运行时用例位于
`busybox`、`tmux`、`mc` 和 `quickjs` 各自的 `packages/<package>/tests/runtime.py`，
其中 mc 包含 mcedit。`--package` 和 `--case` 均可重复指定。测试校验命令退出码、
BusyBox shell/文件/管道操作和挂载、tmux 会话/窗口/pane 输入输出和 detach、
mc 文件管理界面、mcedit 文件保存与重新打开，以及 QuickJS 表达式、JSON、BigInt、
Promise、模块、文件读写和异常退出码。运行前需要
`build/<machine>/images/rootfs.img` 和已生成的 QEMU
启动脚本。完整串口日志默认写入 `build/<machine>/logs/package-smoke.log`，
可用 `--log PATH` 指定其他位置。每次运行启动 rootfs 的临时副本，并在 QEMU
退出后删除副本，不改变原始构建镜像。

## 清理

```sh
./smart-build clean
./smart-build distclean
./smart-build download-clean
```

`download-clean` 也会删除 `downloads/` 下已安装和缓存的工具链。

这些命令可以通过全局选项选择机器，例如
`./smart-build --machine qemu-virt-riscv64 clean`。
