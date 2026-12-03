# 终端集成测试

独立运行器通过终端输入、解码后的 VT 屏幕、独立状态查询和保存文件的精确字节，
验证临时 QEMU rootfs 副本。普通 `python -m pytest` 和 `qemu-smoke` 不运行这些测试。

## 安装与运行

先构建含 tmux、MC 的 `rootfs.img` 和 `rtthread.bin`。测试依赖独立安装，不加入
smart-build 的默认依赖：

```sh
python -m pip install -r tests/runtime/requirements.txt
npm --prefix tests/runtime ci --ignore-scripts
python tests/runtime/run.py --list
python tests/runtime/run.py --preflight --machine qemu-virt-riscv64
python tests/runtime/run.py --machine qemu-virt-riscv64 --case TM-01 --case MC-01
python tests/runtime/run.py --machine qemu-virt-riscv64 --priority P0
```

截至 2026 年 10 月 18 日，RISC-V 基线使用 256 条 MC 条目：

```sh
SBUILD_MC_LARGE_COUNT=256 \
  python tests/runtime/run.py --machine qemu-virt-riscv64 --priority P0
```

完整结果和根因分析见
`documentation/reports/qemu-virt-riscv64-tui-validation-2026-10-18_zh.md`。
K230 构建独立于 QEMU 终端运行器：

```sh
./smart-build doctor --machine k230
./smart-build build all --machine k230
```

构建会生成 `build/k230/images/k230-sdcard.img` 及校验文件和 manifest。烧录与串口验证
需要实际连接 K230D 开发板，本运行器不会自动操作真实硬件。

还需 Node.js、`debugfs`、对应 QEMU 和板卡已安装的交叉编译器。运行器编译测试专用
POSIX 取证探针，把探针和数据注入镜像副本；取证端口仅绑定宿主 loopback。结束时
只终止本次启动的 QEMU。不会修改原始内核/rootfs 镜像，也不会操作真实硬件。

## 结果与限制

证据位于 `build/<machine>/logs/tui-tests/<run-id>/`，包括 `serial.bin`、独立的带
时间戳输入/控制事件、VT 字符网格 JSON 和 PNG、数据与环境清单、`results.json`
及 `report.md`。

`--list` 区分已有执行函数的 `READY` 与 `NOT_IMPLEMENTED`。READY 只表示可执行，
不表示已验证。完整清单有 82 项，目前并非全部已实现。遇到首次失败后停止并保留
现场，不静默重试。未执行或未实现项目不记 PASS；所选测试集未全部通过时返回非零。
预检成功不能代替应用测试通过。

鼠标按应用实际请求的协议编码并通过真实 UART 输入。tmux 状态查询与文件读取走
单独记录的取证通道。尺寸变化使用显式 TTY `TIOCSWINSZ` 通知，不能证明物理终端
自动传播尺寸。解码 PNG 不是人工批准的截图基线。AArch64 与 RISC-V 运行同一套用例；
两者都需要构建含 tmux、mc 和 ncurses 的 `rootfs.img`。本运行器不连接板卡串口、
不烧录硬件。

在 `qemu-virt-aarch64` 上，P0 用例中除“创建八个 pane 后轮换或缩放”的用例
（`TM-06`、`TM-08`、`IN-02`、`IN-08`）外全部通过：这类负载下会有一个 pane 的
shell 退出，`IN-08` 还会报 tmux 用户态 fault。仅创建八个 pane 的用例
（`TM-05`、`TM-07`、`TM-14`）以及全部 mc、编辑器和单 pane 输入用例均通过。
把 pane 命令换成纯阻塞读探针后，同样的缩放不再导致退出，说明触发点是内核中的
shell/pty 交互，而不是测试框架。`qemu-virt-riscv64` 的 `TM-06` 通过。


RISC-V 基线当前明确记录为非 PASS 的限制包括：2048 条目 MC 扩展在 MC 快速搜索面板
分配处触发用户态 fault；MC 可选 subshell/归档路径受 RT-Thread PTY 行为影响而
BLOCKED；非 wide ncurses 将中文文件名显示为问号；mcedit 多缓冲、外部命令和鼠标拖选
路径受当前 keymap/TTY 行为影响而 BLOCKED。这些限制与 ASCII P0 结果分开统计。
