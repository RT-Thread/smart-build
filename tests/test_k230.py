from pathlib import Path
import struct

import pytest

from smart_build.errors import SmartBuildError
from smart_build.domains import k230_image
from smart_build.machines import load_machine
from smart_build.paths import BuildPaths, canonical_machine_name
from smart_build.tasks import tasks_for_target
from smart_build.cli import _graph_tasks


ROOT = Path(__file__).resolve().parents[1]
MACHINE_NAME = "k230"
LEGACY_MACHINE_NAME = "k230d-canmv-atk-dnk230d"

requires_rt_thread_sources = pytest.mark.skipif(
    not (ROOT / "rt-thread").is_dir(),
    reason="requires the local RT-Thread sources",
)


def test_k230_legacy_machine_name_uses_canonical_board_and_output_paths():
    assert canonical_machine_name(LEGACY_MACHINE_NAME) == MACHINE_NAME
    assert load_machine(ROOT, LEGACY_MACHINE_NAME).name == MACHINE_NAME
    assert BuildPaths.for_machine(LEGACY_MACHINE_NAME, root=ROOT).machine == MACHINE_NAME


def test_k230_board_metadata_is_physical_and_static_kernel():
    machine = load_machine(ROOT, MACHINE_NAME)

    assert machine.bsp == "k230"
    assert machine.toolchain_package == "riscv64-linux-musleabi-gcc-latest"
    assert machine.toolchain_version == "12.2.0"
    assert machine.target_triple == "riscv64-linux-musleabi"
    assert machine.prefix == "riscv64-linux-musleabi-"
    assert machine.loader == "ld-musl-riscv64-sf.so.1"
    assert machine.qemu_binary is None
    assert machine.qemu_profile is None
    assert machine.sdcard_image_type == "k230"

    board_image = k230_image.board_image_config(ROOT, MACHINE_NAME)
    assert set(board_image.firmware) == {"boot_prefix", "spl", "uboot", "env", "opensbi"}
    assert board_image.opensbi_payload_offset == "0x20000"
    assert board_image.image_name == f"{MACHINE_NAME}-sdcard.img"
    assert board_image.layout["spl_offset"] == "0x100000"

    kernel_defconfig = machine.kernel_defconfig.read_text(encoding="utf-8")
    assert "CONFIG_SOC_K230D=y" in kernel_defconfig
    assert "# CONFIG_SOC_K230 is not set" in kernel_defconfig
    assert "CONFIG_ARCH_RISCV_XUANTIE=y" in kernel_defconfig
    assert "CONFIG_CONFIG_XUANTIE_SVPBMT=1" in kernel_defconfig
    assert "# CONFIG_ARCH_RISCV_FPU_D is not set" in kernel_defconfig
    assert "CONFIG_BSP_RISCV_FPU_SOFT=y" in kernel_defconfig
    assert "# CONFIG_BSP_RISCV_FPU_D is not set" in kernel_defconfig
    assert "CONFIG_PKG_USING_LWEXT4=y" in kernel_defconfig
    assert "CONFIG_RT_USING_DFS_LWEXT4=y" in kernel_defconfig
    assert "CONFIG_PKG_USING_LWEXT4_LATEST_VERSION=y" in kernel_defconfig
    assert "CONFIG_RT_USING_DFS_PROCFS=y" in kernel_defconfig
    assert "CONFIG_BSP_ROOTFS_TYPE_EXT4=y" in kernel_defconfig
    assert "# CONFIG_BSP_ROOTFS_TYPE_ELMFAT is not set" in kernel_defconfig
    assert "# CONFIG_RT_USING_DFS_ELMFAT is not set" in kernel_defconfig
    assert 'CONFIG_BSP_SD_MNT_DEVNAME="sd0p0"' in kernel_defconfig
    assert "CONFIG_RT_USING_AF_UNIX=y" in kernel_defconfig
    assert "CONFIG_RT_LWIP_NETIF_LOOPBACK=y" in kernel_defconfig
    assert "CONFIG_RT_LWIP_USING_LOOPBACK=y" in kernel_defconfig
    assert "CONFIG_LWIP_NETIF_LOOPBACK=1" in kernel_defconfig
    assert "CONFIG_RT_TICK_PER_SECOND=1000" in kernel_defconfig
    assert "CONFIG_CLOCK_TIMER_FREQ=25000000" in kernel_defconfig
    assert "CONFIG_RT_USING_MSH=y" in kernel_defconfig
    assert "CONFIG_RT_USING_FINSH=y" in kernel_defconfig
    assert "CONFIG_FINSH_USING_MSH=y" in kernel_defconfig
    assert "# CONFIG_LWP_DEBUG_INIT is not set" in kernel_defconfig
    assert "CONFIG_RT_USING_LCD=y" not in kernel_defconfig


@requires_rt_thread_sources
def test_k230_lwip_loopback_port_initializes_the_loopback_netdev():
    loopback_source = (
        ROOT / "rt-thread" / "components" / "net" / "lwip" / "port" / "ethernetif.c"
    ).read_text(encoding="utf-8")

    assert 'netif_find("lo0")' in loopback_source
    assert "netdev_add(netif)" in loopback_source
    assert 'netdev_get_by_name("lo")' in loopback_source
    assert "INIT_APP_EXPORT(lwip_loopback_init);" in loopback_source
    assert "sal_lwip_netdev_set_pf_info" in loopback_source
    assert "RT_LWIP_USING_LOOPBACK" in loopback_source


def test_k230_default_rootfs_is_busybox_only():
    defconfig = (ROOT / "boards" / MACHINE_NAME / "defconfig").read_text(encoding="utf-8")
    values = {
        key: value
        for key, _, value in (
            line.partition("=") for line in defconfig.splitlines() if line.strip()
        )
    }

    assert values["ROOTFS"] == "basic"
    assert not any(key.startswith("PACKAGE_") for key in values)
    assert "ROOTFS_BUILD_MODE" not in values
    assert "ROOTFS_PROFILE" not in values
    assert "ROOTFS_PACKAGE_MODE" not in values


def test_k230_kernel_overlay_mounts_ptyfs_for_terminal_multiplexers():
    overlay = ROOT / "chips" / "k230" / "kernel-overlay" / "applications" / "mnt.c"
    source = overlay.read_text(encoding="utf-8")

    assert 'dfs_mount(RT_NULL, "/dev/pts", "ptyfs"' in source
    assert 'mkdir("/dev/pts", 0755)' in source
    assert 'dfs_mount(RT_NULL, "/proc", "procfs"' in source
    assert "INIT_FS_EXPORT(mnt_procfs);" in source


@requires_rt_thread_sources
def test_k230_sal_accepts_protocol_specific_raw_sockets():
    sal_socket = ROOT / "rt-thread" / "components" / "net" / "sal" / "src" / "sal_socket.c"
    source = sal_socket.read_text(encoding="utf-8")

    assert "((type) == SOCK_RAW && VALID_PROTOCOL(protocol))" in source


@requires_rt_thread_sources
def test_k230_raw_socket_loopback_can_queue_request_and_reply():
    lwipopts = ROOT / "rt-thread" / "components" / "net" / "lwip" / "port" / "lwipopts.h"
    source = lwipopts.read_text(encoding="utf-8")

    assert "#ifdef RT_LWIP_NETIF_LOOPBACK" in source
    assert "#define DEFAULT_RAW_RECVMBOX_SIZE   2" in source


def test_k230_boot_prefix_toc_matches_declared_layout():
    board_image = k230_image.board_image_config(ROOT, MACHINE_NAME)
    prefix = k230_image._read_component(board_image.firmware["boot_prefix"])
    toc_offset = k230_image._parse_size(ROOT, "toc_offset", board_image.layout["toc_offset"])
    expected = (
        ("spl", 0x100000, 0),
        ("uboot_env", 0x1E0000, 0x10000),
        ("uboot", 0x200000, 0),
        ("rtt", 0xA00000, 0x400000),
        ("rootfs", 0x1000000, 0),
    )
    for index, (name, offset, size) in enumerate(expected):
        raw_name, actual_offset, actual_size, _load, _boot = struct.unpack_from(
            "<32sQQBB", prefix, toc_offset + index * 64
        )
        assert raw_name.split(b"\0", 1)[0].decode() == name
        assert actual_offset == offset
        assert actual_size == size


def test_k230_all_plan_contains_kernel_and_selected_rootfs_without_qemu():
    machine = load_machine(ROOT, MACHINE_NAME)
    paths = BuildPaths.for_machine(MACHINE_NAME, root=ROOT)

    tasks = tasks_for_target("all", machine, paths, resolve_real=False)

    task_ids = [task.id for task in tasks]
    assert "kernel:build" in task_ids
    assert "busybox-rootfs:image" in task_ids
    assert "rootfs:image" not in task_ids
    assert "image:assemble" in task_ids
    assert all(not task.id.startswith("qemu-") for task in tasks)


def test_k230_qemu_script_is_rejected():
    machine = load_machine(ROOT, MACHINE_NAME)
    paths = BuildPaths.for_machine(MACHINE_NAME, root=ROOT)

    with pytest.raises(SmartBuildError, match="does not provide QEMU metadata"):
        tasks_for_target("qemu-script", machine, paths, resolve_real=False)


def test_k230_graph_uses_kernel_plan():
    paths = BuildPaths.for_machine(MACHINE_NAME, root=ROOT)

    tasks = _graph_tasks(MACHINE_NAME, paths)

    task_ids = [task.id for task in tasks]
    assert "kernel:build" in task_ids
    assert "busybox-rootfs:image" in task_ids


def test_k230_uses_env_sdk_package_without_vendor_discovery():
    machine = load_machine(ROOT, MACHINE_NAME)

    assert machine.toolchain_releases[0].package == "riscv64-linux-musleabi-gcc-latest"


def test_k230_all_plan_includes_sdcard_image():
    machine = load_machine(ROOT, MACHINE_NAME)
    paths = BuildPaths.for_machine(MACHINE_NAME, root=ROOT)

    tasks = tasks_for_target("all", machine, paths, resolve_real=False)

    sdcard = [task for task in tasks if task.id == "sdcard:image"]
    assert len(sdcard) == 1
    task = sdcard[0]
    assert task.deps == ("kernel:build", "busybox-rootfs:image")
    assert all(output.parent == paths.images_dir for output in task.outputs)
    assert task.placeholder is True


def test_k230_all_plan_orders_sdcard_image_last():
    machine = load_machine(ROOT, MACHINE_NAME)
    paths = BuildPaths.for_machine(MACHINE_NAME, root=ROOT)

    tasks = tasks_for_target("all", machine, paths, resolve_real=False)

    assert tasks[-1].id == "sdcard:image"


def test_k230_kernel_target_excludes_sdcard_image():
    machine = load_machine(ROOT, MACHINE_NAME)
    paths = BuildPaths.for_machine(MACHINE_NAME, root=ROOT)

    tasks = tasks_for_target("kernel", machine, paths, resolve_real=False)

    assert all(task.id != "sdcard:image" for task in tasks)


def test_k230_sdcard_target_includes_kernel_and_rootfs():
    machine = load_machine(ROOT, MACHINE_NAME)
    paths = BuildPaths.for_machine(MACHINE_NAME, root=ROOT)

    tasks = tasks_for_target("sdcard", machine, paths, resolve_real=False)

    task_ids = [task.id for task in tasks]
    assert "kernel:build" in task_ids
    assert "busybox-rootfs:image" in task_ids
    assert task_ids[-1] == "sdcard:image"


def test_qemu_sdcard_target_is_rejected():
    machine = load_machine(ROOT, "qemu-virt-aarch64")
    paths = BuildPaths.for_machine("qemu-virt-aarch64", root=ROOT)

    with pytest.raises(SmartBuildError, match="sdcard is unavailable"):
        tasks_for_target("sdcard", machine, paths, resolve_real=False)


@requires_rt_thread_sources
def test_k230_uses_rt_thread_soc_memory_layout():
    source = ROOT / "rt-thread" / "bsp" / "k230"
    kconfig = (source / "Kconfig").read_text(encoding="utf-8")
    text = (source / "board" / "mem_layout.h").read_text(encoding="utf-8")

    assert "config SOC_K230D" in kconfig
    assert "#if !defined(SOC_K230) && !defined(SOC_K230D)" in text
    assert "0x8000000" in text  # 128M DDR
    assert "0x3A00000" in text  # 58M rtsmart region
    assert "0x800000" in text  # 8M kernel heap
    assert "0x4600000" in text  # 70M MMZ


@requires_rt_thread_sources
def test_k230_rt_thread_bsp_mounts_selected_ext4_rootfs():
    source = ROOT / "rt-thread" / "bsp" / "k230"
    kconfig = (source / "Kconfig").read_text(encoding="utf-8")
    mount_source = (source / "applications" / "mnt.c").read_text(encoding="utf-8")

    assert "config BSP_ROOTFS_TYPE_EXT4" in kconfig
    assert "select PKG_USING_LWEXT4" in kconfig
    assert "defined(BSP_ROOTFS_TYPE_EXT4)" in mount_source
    assert 'filesystem = "ext";' in mount_source
    assert 'filesystem = "elm";' in mount_source
    assert 'dfs_mount(RT_NULL, "/dev/shm"' not in mount_source
    assert "defined(RT_USING_DFS_PROCFS)" in mount_source
    assert "!defined(RT_USING_DM)" in mount_source
    assert 'dfs_mount(RT_NULL, "/proc", "procfs"' in mount_source
    assert "INIT_FS_EXPORT(mnt_procfs);" in mount_source

    block_partition = (
        ROOT / "rt-thread" / "components" / "drivers" / "block" / "partitions" / "dfs.c"
    ).read_text(encoding="utf-8")
    assert 'blk_put_partition(disk, "dfs", part.offset, part.size, i)' in block_partition


def test_qemu_machine_all_plan_has_no_sdcard_image():
    machine = load_machine(ROOT, "qemu-virt-aarch64")
    paths = BuildPaths.for_machine("qemu-virt-aarch64", root=ROOT)

    tasks = tasks_for_target("all", machine, paths, resolve_real=False)

    assert all(task.id != "sdcard:image" for task in tasks)
