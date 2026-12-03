from pathlib import Path
from types import SimpleNamespace

import pytest

from smart_build.config import load_defconfig
from smart_build.domains.qemu import (
    QEMU_PROFILES,
    _script_text,
    get_qemu_profile,
    machine_has_optional_qemu,
    machine_supports_qemu,
    qemu_command,
    qemu_profile_power_of_two,
    qemu_support_problem,
)
from smart_build.errors import SmartBuildError
from smart_build.machines import Machine, load_machine


@pytest.mark.parametrize(
    ("machine", "serial_driver", "interrupt_driver"),
    (
        ("qemu-virt-aarch64", "RT_SERIAL_PL011", "RT_PIC_ARM_GIC"),
        ("qemu-virt-riscv64", "RT_SERIAL_8250", "RT_PIC_SIFIVE_PLIC"),
    ),
)
def test_virt_kernel_defaults_use_qemu_device_tree(machine, serial_driver, interrupt_driver):
    root = Path(__file__).resolve().parents[1]
    config = load_defconfig(root / "boards" / machine / "kernel_defconfig")
    for symbol in (
        "RT_USING_SMART",
        "RT_USING_DFS_PROCFS",
        "RT_USING_DFS_PROCFS_OFW",
        "RT_USING_DM",
        "RT_USING_OFW",
        "RT_USING_DMA",
        "RT_USING_BLK",
        "RT_USING_VIRTIO",
        "RT_VIRTIO_TRANSPORT_MMIO",
        "RT_VIRTIO_BLK",
        "RT_USING_PIC",
        serial_driver,
        interrupt_driver,
    ):
        assert config.get(f"CONFIG_{symbol}") == "y", symbol
    assert config["CONFIG_RT_USING_BUILTIN_FDT"] == "n"
    assert config["CONFIG_RT_USING_FDT"] == "n"
    assert config["CONFIG_RT_USING_LEGACY_VIRTIO"] == "n"
    assert config["CONFIG_RT_VER_NUM"] == "0x50400"
    assert config["CONFIG_RT_VIRTIO_9P"] == "n"
    assert config["CONFIG_RT_VIRTIO_GPU"] == "n"
    if machine == "qemu-virt-riscv64":
        assert config["CONFIG_RT_USING_RISCV_NEW_COMMON"] == "y"
        assert config["CONFIG_BSP_QEMU_RISCV64"] == "y"
        assert config["CONFIG_ARCH_REMAP_KERNEL"] == "y"
        assert config["CONFIG_RT_USING_RESET"] == "y"
        assert config["CONFIG_RT_USING_CLK"] == "y"
        assert config["CONFIG_RT_PAGE_MPR_SIZE_DYNAMIC"] == "y"
        assert config["CONFIG_RT_USING_MEMBLOCK"] == "y"
        assert "CONFIG_ARCH_USING_RISCV_COMMON64" not in config


def test_aarch64_qemu_command_passes_rootfs_bootargs():
    machine = SimpleNamespace(
        qemu_profile="virt-aarch64",
        qemu_binary="qemu-system-aarch64",
        qemu_machine="virt",
        qemu_cpu="max",
    )
    command = qemu_command(machine, rootfs_format="ext4")
    assert command[command.index("-smp") + 1] == "1"
    assert command[command.index("-m") + 1] == "256M"
    assert "-append" in command
    bootargs = command[command.index("-append") + 1]
    assert "console=ttyAMA0" in bootargs
    assert "root=vda0" in bootargs
    assert "rootfstype=ext" in bootargs


def test_riscv64_qemu_command_passes_rootfs_bootargs():
    machine = SimpleNamespace(
        qemu_profile="virt-riscv64",
        qemu_binary="qemu-system-riscv64",
        qemu_machine="virt",
        qemu_cpu=None,
    )
    command = qemu_command(machine, rootfs_format="ext4")
    assert command[command.index("-cpu") + 1] == "rv64,sv48=off,sv57=off"
    assert command[command.index("-global") + 1] == "virtio-mmio.force-legacy=false"
    assert "-append" in command
    bootargs = command[command.index("-append") + 1]
    assert "console=ttyS0" in bootargs
    assert "earlycon=sbi" in bootargs
    assert "cma=8M" in bootargs
    assert "coherent_pool=2M" in bootargs
    assert "root=vda0" in bootargs
    assert "rootfstype=ext" in bootargs
    assert command[command.index("-serial") + 1] == "mon:stdio"


def test_riscv64_qemu_command_preserves_cpu_selection_with_sv39():
    machine = SimpleNamespace(
        qemu_profile="virt-riscv64",
        qemu_binary="qemu-system-riscv64",
        qemu_machine="virt",
        qemu_cpu="max",
    )
    command = qemu_command(machine)
    assert command[command.index("-cpu") + 1] == "max,sv48=off,sv57=off"


def test_vexpress_a9_qemu_command_uses_sd_image():
    machine = SimpleNamespace(
        qemu_profile="vexpress-a9",
        qemu_binary="qemu-system-arm",
        qemu_machine="vexpress-a9",
        qemu_cpu=None,
    )
    command = qemu_command(machine, rootfs_format="ext4")
    assert command[command.index("-m") + 1] == "128M"
    assert "-sd" in command
    assert "-append" not in command


def test_unknown_qemu_profile_is_rejected():
    machine = SimpleNamespace(
        qemu_profile="unknown-profile",
        qemu_binary="qemu-system-x86_64",
        qemu_machine="pc",
        qemu_cpu=None,
    )
    with pytest.raises(SmartBuildError) as error:
        qemu_command(machine)
    assert "unsupported qemu profile" in str(error.value)


def test_virt_aarch64_profile_requires_cpu():
    machine = SimpleNamespace(
        qemu_profile="virt-aarch64",
        qemu_binary="qemu-system-aarch64",
        qemu_machine="virt",
        qemu_cpu=None,
    )
    with pytest.raises(SmartBuildError) as error:
        qemu_command(machine)
    assert "requires qemu.cpu" in str(error.value)


def test_custom_device_tree_is_added_to_qemu_command():
    machine = SimpleNamespace(
        qemu_profile="virt-aarch64",
        qemu_binary="qemu-system-aarch64",
        qemu_machine="virt",
        qemu_cpu="max",
        devicetree_source=Path("boards/demo/virt.dts"),
        qemu_bootargs=None,
    )
    command = qemu_command(machine)
    assert command[command.index("-dtb") + 1] == "images/devicetree.dtb"


def test_qemu_script_tree_options_replace_default_dtb():
    machine = SimpleNamespace(
        qemu_profile="virt-aarch64",
        devicetree_source=Path("boards/demo/virt.dts"),
    )
    command = [
        "qemu-system-aarch64",
        "-kernel",
        "images/rtthread.bin",
        "-append",
        "console=ttyAMA0",
        "-dtb",
        "images/devicetree.dtb",
    ]
    script = _script_text(command, machine)
    assert "--dtb FILE|--auto-dtb" in script
    assert 'cmd+=(-dtb "${DTB}")' in script
    assert script.count('cmd+=(-dtb "${DTB}")') == 1
    assert script.count("images/devicetree.dtb") == 1
    assert "  -dtb\n" not in script


def test_board_device_tree_metadata_is_board_relative(tmp_path):
    board = tmp_path / "boards" / "demo"
    (board / "devicetree" / "include").mkdir(parents=True)
    (board / "devicetree" / "virt.dts").write_text("/dts-v1/; / {};\n", encoding="utf-8")
    (board / "board.yaml").write_text(
        "schema_version: 1\nkind: board\nname: demo\nversion: 0.1.0\n"
        "arch: aarch64\nbsp: demo\nkernel_defconfig: kernel_defconfig\n"
        "toolchain:\n  package: demo-toolchain\n  target: demo\n  prefix: demo-\n"
        "qemu:\n  binary: qemu-system-aarch64\n  profile: virt-aarch64\n  machine: virt\n  cpu: max\n"
        "devicetree:\n  source: devicetree/virt.dts\n  include_dirs:\n    - devicetree/include\n",
        encoding="utf-8",
    )
    machine = load_machine(tmp_path, "demo")
    assert machine.devicetree_source.name == "virt.dts"
    assert machine.devicetree_include_dirs[0].name == "include"

    (board / "devicetree" / "escape.dts").symlink_to(tmp_path / "outside.dts")
    with pytest.raises(SmartBuildError, match="must stay under"):
        (board / "board.yaml").write_text(
            (board / "board.yaml").read_text(encoding="utf-8").replace(
                "devicetree/virt.dts", "devicetree/escape.dts"
            ),
            encoding="utf-8",
        )
        load_machine(tmp_path, "demo")


def test_power_of_two_comes_from_profile_data():
    assert qemu_profile_power_of_two("vexpress-a9") is True
    assert qemu_profile_power_of_two("virt-aarch64") is False
    assert qemu_profile_power_of_two("virt-riscv64") is False
    assert qemu_profile_power_of_two(None) is False
    assert get_qemu_profile("vexpress-a9").power_of_two is True
    assert set(QEMU_PROFILES) == {"virt-aarch64", "virt-riscv64", "vexpress-a9"}


def test_riscv64_qemu_kernel_supports_tmux_runtime_primitives():
    root = Path(__file__).resolve().parents[1]
    defconfig = (
        root / "boards" / "qemu-virt-riscv64" / "kernel_defconfig"
    ).read_text(encoding="utf-8")
    overlay = (
        root
        / "boards"
        / "qemu-virt-riscv64"
        / "kernel-overlay"
        / "applications"
        / "mnt.c"
    ).read_text(encoding="utf-8")

    assert "CONFIG_RT_USING_POSIX_SOCKET=y" in defconfig
    assert "CONFIG_RT_USING_AF_UNIX=y" in defconfig
    assert "CONFIG_RT_USING_DFS_PROCFS=y" in defconfig
    assert "CONFIG_RT_USING_POSIX_EPOLL=y" in defconfig
    assert "CONFIG_RT_USING_POSIX_SIGNALFD=y" in defconfig
    assert "CONFIG_RT_USING_SERIAL_BYPASS=y" in defconfig
    assert "CONFIG_RT_LWIP_USING_LOOPBACK=y" in defconfig
    assert 'dfs_mount(RT_NULL, "/dev/pts", "ptyfs"' in overlay
    assert 'dfs_mount(RT_NULL, "/proc", "procfs"' in overlay
    assert "ROOTFS_MOUNT_RETRIES" in overlay
    assert 'rt_device_find("virtio-blk0")' in overlay
    assert "rt_thread_mdelay(ROOTFS_MOUNT_RETRY_DELAY)" in overlay


def test_riscv64_qemu_kernel_supports_device_tree_driver_model():
    root = Path(__file__).resolve().parents[1]
    defconfig = (root / "boards/qemu-virt-riscv64/kernel_defconfig").read_text(encoding="utf-8")
    for symbol in (
        "BSP_QEMU_RISCV64", "RT_USING_RISCV_NEW_COMMON", "RT_USING_DM",
        "RT_USING_OFW", "RT_USING_PIC", "RT_PIC_SIFIVE_PLIC", "RT_SERIAL_8250",
        "RT_USING_DMA", "RT_USING_RESET", "RT_USING_BLK",
        "RT_VIRTIO_TRANSPORT_MMIO", "RT_VIRTIO_BLK",
    ):
        assert f"CONFIG_{symbol}=y" in defconfig
    overlay = (
        root / "boards/qemu-virt-riscv64/kernel-overlay/applications/mnt.c"
    ).read_text(encoding="utf-8")
    assert "#ifndef RT_USING_DM\n    (void)mnt_rootfs();" in overlay
    assert "INIT_FS_EXPORT(mnt_init);" in overlay

def test_optional_host_tools_record_device_tree_tools(tmp_path):
    from smart_build.doctor import host_tools_record

    board = tmp_path / "boards" / "demo"
    (board / "devicetree").mkdir(parents=True)
    (board / "devicetree" / "virt.dts").write_text("/dts-v1/; / {};\n", encoding="utf-8")
    (board / "board.yaml").write_text(
        "schema_version: 1\nkind: board\nname: demo\nversion: 0.1.0\n"
        "arch: aarch64\nbsp: demo\nkernel_defconfig: kernel_defconfig\n"
        "toolchain:\n  package: demo-toolchain\n  target: demo\n  prefix: demo-\n"
        "devicetree:\n  source: devicetree/virt.dts\n",
        encoding="utf-8",
    )
    machine = load_machine(tmp_path, "demo")

    records = host_tools_record(machine=machine, required=False)

    # Custom DTS builds shell out to cpp/dtc; a normal manifest must still name
    # them even though discovery stays optional.
    for name in ("cpp", "dtc"):
        from shutil import which

        if which(name) is not None:
            assert name in records


def _board_machine(**overrides):
    fields = dict(
        name="physical", arch="riscv64", bsp="physical", kernel_defconfig=Path("kernel_defconfig"),
        toolchain_package="riscv64-gcc", target_triple="riscv64-linux-musleabi",
        prefix="riscv64-linux-musleabi-", loader=None,
        qemu_binary="qemu-system-riscv64", qemu_profile="virt-riscv64",
        qemu_machine="virt", qemu_cpu=None,
    )
    fields.update(overrides)
    return Machine(**fields)


def test_native_board_is_the_emulated_target():
    machine = _board_machine()
    assert machine.qemu_role == "native"
    assert machine_supports_qemu(machine)
    assert not machine_has_optional_qemu(machine)


def test_physical_board_can_declare_optional_qemu_emulation():
    machine = _board_machine(qemu_role="emulation")
    assert machine_supports_qemu(machine)
    assert machine_has_optional_qemu(machine)


@pytest.mark.parametrize("field", ["qemu_binary", "qemu_profile", "qemu_machine"])
def test_incomplete_qemu_metadata_is_reported(field):
    machine = _board_machine(**{field: None})
    assert not machine_supports_qemu(machine)
    assert "does not provide QEMU metadata" in qemu_support_problem(machine)


def test_unimplemented_profile_is_a_problem_not_a_crash():
    machine = _board_machine(qemu_profile="no-such-profile")
    problem = qemu_support_problem(machine)
    assert problem == "declares unimplemented QEMU profile 'no-such-profile'"
    assert not machine_supports_qemu(machine)


def test_board_metadata_rejects_unknown_qemu_role(tmp_path):
    board = tmp_path / "boards" / "demo"
    board.mkdir(parents=True)
    (board / "board.yaml").write_text(
        "schema_version: 1\nkind: board\nname: demo\nversion: 0.1.0\n"
        "arch: riscv64\nbsp: demo\nkernel_defconfig: kernel_defconfig\n"
        "toolchain:\n  package: demo\n  target: demo\n  prefix: demo-\n"
        "qemu:\n  binary: qemu-system-riscv64\n  profile: virt-riscv64\n"
        "  machine: virt\n  role: emulated-typo\n",
        encoding="utf-8",
    )
    with pytest.raises(SmartBuildError, match="qemu.role must be one of"):
        load_machine(tmp_path, "demo")


def _write_emulation_board(root, profile):
    board = root / "boards" / "phys"
    board.mkdir(parents=True)
    (board / "board.yaml").write_text(
        "schema_version: 1\nkind: board\nname: phys\nversion: 0.1.0\n"
        "arch: riscv64\nbsp: phys\nkernel_defconfig: kernel_defconfig\n"
        "toolchain:\n  package: demo\n  target: riscv64-linux-musleabi\n"
        "  prefix: riscv64-linux-musleabi-\n"
        "qemu:\n  binary: qemu-system-riscv64\n"
        f"  profile: {profile}\n  machine: virt\n  role: emulation\n",
        encoding="utf-8",
    )
    (board / "defconfig").write_text(
        'MACHINE="phys"\nARCH="riscv64"\nBSP="phys"\nROOTFS="basic"\n'
        'ROOTFS_IMAGE_FORMAT="ext4"\nROOTFS_IMAGE_SIZE_MB="16"\n',
        encoding="utf-8",
    )
    (board / "kernel_defconfig").write_text("", encoding="utf-8")


def test_optional_emulation_keeps_qemu_out_of_the_all_plan(tmp_path):
    from smart_build.paths import BuildPaths
    from smart_build.planner import tasks_for_target

    _write_emulation_board(tmp_path, "virt-riscv64")
    machine = load_machine(tmp_path, "phys")
    paths = BuildPaths.for_machine("phys", root=tmp_path)

    task_ids = [task.id for task in tasks_for_target("all", machine, paths, resolve_real=False)]

    assert "kernel:build" in task_ids
    assert all(not task_id.startswith("qemu-") for task_id in task_ids)

    # An explicit qemu-script request still works: the add-on stays available,
    # it just is not part of the default hardware build.
    script_ids = [
        task.id for task in tasks_for_target("qemu-script", machine, paths, resolve_real=False)
    ]
    assert "qemu-script:generate" in script_ids


def test_unimplemented_profile_does_not_break_the_main_build(tmp_path):
    from smart_build.paths import BuildPaths
    from smart_build.planner import tasks_for_target

    _write_emulation_board(tmp_path, "no-such-profile")
    machine = load_machine(tmp_path, "phys")
    paths = BuildPaths.for_machine("phys", root=tmp_path)

    # A typo in an optional QEMU block must never fail a hardware build.
    task_ids = [task.id for task in tasks_for_target("all", machine, paths, resolve_real=False)]
    assert "kernel:build" in task_ids
    with pytest.raises(SmartBuildError, match="unimplemented QEMU profile"):
        tasks_for_target("qemu-script", machine, paths, resolve_real=False)


def test_doctor_treats_emulator_as_optional_for_physical_boards(tmp_path, monkeypatch):
    from smart_build import doctor

    _write_emulation_board(tmp_path, "virt-riscv64")
    machine = load_machine(tmp_path, "phys")
    monkeypatch.setattr(doctor.shutil, "which", lambda name: None)

    checks = doctor._qemu_host_checks(machine)

    assert len(checks) == 1
    assert checks[0].name.endswith("(optional)")
    assert "not found" in checks[0].detail
    assert checks[0].path is None


def test_doctor_requires_emulator_for_native_qemu_boards(monkeypatch):
    from smart_build import doctor

    machine = load_machine(Path(__file__).resolve().parents[1], "qemu-virt-riscv64")
    monkeypatch.setattr(doctor.shutil, "which", lambda name: None)

    with pytest.raises(SmartBuildError, match="required host tool not found"):
        doctor._qemu_host_checks(machine)


def test_host_tools_record_skips_optional_emulator(tmp_path):
    from smart_build.doctor import host_tools_record

    _write_emulation_board(tmp_path, "virt-riscv64")
    machine = load_machine(tmp_path, "phys")

    records = host_tools_record(machine=machine, required=False)

    # An emulation board's main build must not require the emulator, so it is
    # not recorded as a host tool for manifests either.
    assert "qemu-system-riscv64" not in records
