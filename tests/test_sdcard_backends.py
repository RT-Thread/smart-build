"""Tests for the sdcard image backend registry (domains/sdcard.py)."""

import gzip
import hashlib
from pathlib import Path

import pytest

from smart_build.domains import k230_image, sdcard
from smart_build.errors import SmartBuildError
from smart_build.machines import load_machine
from smart_build.paths import BuildPaths
from smart_build.tasks import tasks_for_target


ROOT = Path(__file__).resolve().parents[1]


def test_k230_backend_is_registered():
    assert sdcard.supported_sdcard_types() == frozenset({"k230"})
    backend = sdcard.get_sdcard_backend("k230")
    for attribute in sdcard._BACKEND_PROTOCOL:
        assert hasattr(backend, attribute)


def test_unknown_backend_type_is_rejected():
    with pytest.raises(SmartBuildError) as error:
        sdcard.get_sdcard_backend("rk35xx")

    assert error.value.code == "CONFIG"
    assert "rk35xx" in str(error.value)
    assert "k230" in str(error.value)


def _write_board(root, name, layout, image_name=None):
    board = root / "boards" / name
    board.mkdir(parents=True)
    firmware = board / "firmware"
    firmware.mkdir()
    boot_prefix = firmware / "boot-prefix.img.gz"
    with gzip.GzipFile(filename=str(boot_prefix), mode="wb", mtime=0) as handle:
        handle.write(bytes(16 * 1024 * 1024))
    components = {
        "boot_prefix": boot_prefix,
        "spl": firmware / "spl.bin",
        "uboot": firmware / "uboot.bin",
        "env": firmware / "env.bin",
        "opensbi": firmware / "opensbi.bin",
    }
    for name_, path in components.items():
        if name_ != "boot_prefix":
            path.write_bytes(name_.encode("ascii"))

    def checksum(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    image_line = f"  image_name: {image_name}\n" if image_name else ""
    layout_lines = "\n".join(f"    {key}: {value}" for key, value in layout.items())
    (board / "board.yaml").write_text(
        f"""schema_version: 1
kind: board
name: {name}
version: 0.1.0
arch: riscv64
bsp: k230
kernel_defconfig: kernel_defconfig
toolchain:
  package: riscv64-linux-musleabi-gcc-latest
  version: 12.2.0
  target: riscv64-linux-musleabi
  prefix: riscv64-linux-musleabi-
  loader: none
sdcard_image:
  type: k230
  firmware:
    boot_prefix:
      path: firmware/boot-prefix.img.gz
      sha256: {checksum(components['boot_prefix'])}
      compression: gzip
      size: 16M
    spl:
      path: firmware/spl.bin
      sha256: {checksum(components['spl'])}
    uboot:
      path: firmware/uboot.bin
      sha256: {checksum(components['uboot'])}
    env:
      path: firmware/env.bin
      sha256: {checksum(components['env'])}
    opensbi:
      path: firmware/opensbi.bin
      sha256: {checksum(components['opensbi'])}
      payload_offset: 0x20000
{image_line}  layout:
{layout_lines}
""",
        encoding="utf-8",
    )
    (board / "defconfig").write_text(
        f"MACHINE={name}\nROOTFS=basic\n", encoding="utf-8"
    )
    return board


_K230_LAYOUT = {
    "toc_offset": '"0xe0000"',
    "spl_offset": '"0x100000"',
    "uboot_env_offset": '"0x1e0000"',
    "uboot_env_size": '"0x10000"',
    "uboot_offset": '"0x200000"',
    "rtt_offset": 10_485_760,  # 10M, accepted as a YAML int
    "rtt_size": "4M",
    "rtt_boot": '"0x3"',
    "rootfs_offset": "16M",
    "rootfs_partition_type": '"0x83"',
}


def test_new_k230_board_needs_no_core_changes(tmp_path):
    # A second K230-family board is pure data: its firmware source, layout,
    # and artifact names come from board.yaml and flow through the registry.
    board_name = "k230d-canmv-other"
    _write_board(tmp_path, board_name, dict(_K230_LAYOUT), image_name="other-sdcard.img")

    machine = load_machine(tmp_path, board_name)
    assert machine.sdcard_image_type == "k230"

    config = k230_image.board_image_config(tmp_path, board_name)
    assert config.image_name == "other-sdcard.img"
    assert config.genimage_name == f"sysimage-{board_name}.img"
    assert config.layout["rtt_offset"] == "0xa00000"
    assert config.layout["spl_offset"] == "0x100000"

    paths = BuildPaths.for_machine(board_name, root=tmp_path)
    tasks = tasks_for_target("sdcard", machine, paths, resolve_real=False)
    sdcard_task = next(task for task in tasks if task.id == "sdcard:image")
    assert sdcard_task.placeholder is True
    assert (paths.images_dir / "other-sdcard.img") in sdcard_task.outputs


def test_board_layout_is_validated_at_load_time(tmp_path):
    board_name = "k230d-broken"
    layout = dict(_K230_LAYOUT)
    del layout["spl_offset"]
    layout["bogus_key"] = "1"
    _write_board(tmp_path, board_name, layout)

    with pytest.raises(SmartBuildError) as error:
        load_machine(tmp_path, board_name)

    message = str(error.value)
    assert error.value.code == "CONFIG"
    assert "bogus_key" in message or "spl_offset" in message


def test_unknown_sdcard_type_is_rejected_at_load_time(tmp_path):
    board = tmp_path / "boards" / "rk3568-evb"
    board.mkdir(parents=True)
    (board / "board.yaml").write_text(
        """schema_version: 1
kind: board
name: rk3568-evb
version: 0.1.0
arch: aarch64
bsp: rk3568
kernel_defconfig: kernel_defconfig
toolchain:
  package: aarch64-linux-musleabi-gcc-latest
  version: 12.2.0
  target: aarch64-linux-musleabi
  prefix: aarch64-linux-musleabi-
sdcard_image:
  type: rk35xx
""",
        encoding="utf-8",
    )

    with pytest.raises(SmartBuildError) as error:
        load_machine(tmp_path, "rk3568-evb")

    assert "rk35xx" in str(error.value)
    assert "k230" in str(error.value)


def test_backend_kconfig_fragment_defines_its_config_keys():
    machine = load_machine(ROOT, "k230")
    fragment = sdcard.get_sdcard_backend("k230").kconfig_fragment(machine)
    for key in k230_image.CONFIG_KEYS:
        assert f"config {key}" in fragment
