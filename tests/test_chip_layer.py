"""Contracts for the chip layer, toolchain catalog and arch table."""

import io
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from smart_build.arches import ARCHES, arch_env, arch_for_target, get_arch
from smart_build.domains import k230_image
from smart_build.domains.binary_checks import expected_readelf_machine
from smart_build.domains.kernel import _apply_machine_overlays, _overlay_inputs
from smart_build.errors import SmartBuildError
from smart_build.machines import list_machines, load_machine


ROOT = Path(__file__).resolve().parents[1]


def _copy_chip_project(tmp_path):
    shutil.copytree(ROOT / "toolchains", tmp_path / "toolchains")
    shutil.copytree(ROOT / "chips", tmp_path / "chips")
    shutil.copytree(ROOT / "boards" / "k230", tmp_path / "boards" / "k230")
    return tmp_path


def test_every_board_arch_and_toolchain_target_is_in_the_arch_table():
    for machine in list_machines(ROOT):
        arch = get_arch(machine.arch)
        assert arch_for_target(machine.target_triple) is arch


def test_arch_table_drives_package_environment_and_readelf_checks():
    toolchain = SimpleNamespace(target="riscv64-linux-musleabi")
    assert arch_env(toolchain) == {
        "SMART_BUILD_ARCH": "riscv64",
        "SMART_BUILD_CMAKE_SYSTEM_PROCESSOR": "riscv64",
    }
    assert expected_readelf_machine(toolchain)["display"] == "RISC-V"
    assert ARCHES["arm"].time64_compat is True
    with pytest.raises(SmartBuildError, match="unsupported target architecture"):
        arch_for_target("mips-linux-musl")


def test_k230_board_inherits_chip_defaults():
    machine = load_machine(ROOT, "k230")
    assert machine.chip == "k230"
    assert machine.arch == "riscv64"
    assert machine.bsp == "k230"
    assert machine.kernel_defconfig == (ROOT / "boards" / "k230" / "kernel_defconfig").resolve()
    # The shared riscv64 toolchain catalog provides a verified download.
    assert machine.toolchain_releases[0].downloadable
    assert machine.description_paths == (
        ROOT / "boards" / "k230" / "board.yaml",
        ROOT / "chips" / "k230" / "chip.yaml",
        ROOT / "toolchains" / "riscv64-linux-musleabi.yaml",
    )
    # Layout comes from the chip, firmware from the board.
    image = k230_image.machine_image_config(machine)
    assert image.layout["rtt_offset"] == "10M"
    assert image.firmware["spl"].path.is_relative_to((ROOT / "boards" / "k230").resolve())


def test_second_board_on_a_chip_only_declares_its_differences(tmp_path):
    root = _copy_chip_project(tmp_path)
    board = root / "boards" / "k230-other"
    board.mkdir()
    shutil.copytree(root / "boards" / "k230" / "firmware", board / "firmware")
    shutil.copy2(root / "boards" / "k230" / "kernel_defconfig", board / "kernel_defconfig")
    text = (root / "boards" / "k230" / "board.yaml").read_text(encoding="utf-8")
    text = text.replace("name: k230\n", "name: k230-other\n")
    text = text.replace("sdcard_image:\n", "sdcard_image:\n  image_name: other.img\n  layout:\n    rtt_size: 6M\n", 1)
    (board / "board.yaml").write_text(text, encoding="utf-8")

    machine = load_machine(root, "k230-other")
    image = k230_image.machine_image_config(machine)
    assert image.image_name == "other.img"
    # Mappings merge key by key: one overridden layout key, the rest inherited.
    assert image.layout["rtt_size"] == "6M"
    assert image.layout["spl_offset"] == "0x100000"
    assert machine.kernel_overlay_dirs() == (
        root / "chips" / "k230" / "kernel-overlay",
        board / "kernel-overlay",
    )


def test_board_files_override_chip_files_and_overlays_apply_chip_first(tmp_path):
    root = _copy_chip_project(tmp_path)
    board_dir = root / "boards" / "k230"
    chip_overlay = root / "chips" / "k230" / "kernel-overlay"
    (chip_overlay / "shared.c").write_text("chip\n", encoding="utf-8")
    board_overlay = board_dir / "kernel-overlay" / "applications"
    board_overlay.mkdir(parents=True)
    (board_overlay / "mnt.c").write_text("board\n", encoding="utf-8")

    machine = load_machine(root, "k230")
    bsp = tmp_path / "bsp"
    context = {"bsp": bsp, "overlay_dirs": machine.kernel_overlay_dirs()}
    assert board_overlay / "mnt.c" in _overlay_inputs(context)
    _apply_machine_overlays(context, io.StringIO())
    assert (bsp / "applications" / "mnt.c").read_text(encoding="utf-8") == "board\n"
    assert (bsp / "shared.c").read_text(encoding="utf-8") == "chip\n"


def test_unknown_chip_and_toolchain_references_are_config_errors(tmp_path):
    root = _copy_chip_project(tmp_path)
    path = root / "boards" / "k230" / "board.yaml"
    original = path.read_text(encoding="utf-8")

    path.write_text(original.replace("chip: k230", "chip: missing"), encoding="utf-8")
    with pytest.raises(SmartBuildError, match="unknown chip 'missing'") as error:
        load_machine(root, "k230")
    assert error.value.code == "CONFIG"

    path.write_text(original + "toolchain: missing-toolchain\n", encoding="utf-8")
    with pytest.raises(SmartBuildError, match="unknown toolchain 'missing-toolchain'"):
        load_machine(root, "k230")
