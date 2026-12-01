"""Tests for generated board Kconfigs (board_kconfig.py)."""

from pathlib import Path

from smart_build.board_kconfig import (
    GENERATED_HEADER,
    generate_board_kconfig_files,
    machine_symbol,
    toolchain_symbol,
)


ROOT = Path(__file__).resolve().parents[1]


def test_symbol_names_follow_mechanical_rules():
    assert machine_symbol("k230") == "MACHINE_K230"
    assert (
        toolchain_symbol("qemu-vexpress-a9", "12.2.0")
        == "TOOLCHAIN_QEMU_VEXPRESS_A9_12_2_0"
    )


def test_checked_in_board_kconfigs_match_generator_output():
    generated = generate_board_kconfig_files(ROOT)
    for relative, text in generated.items():
        path = ROOT / relative
        assert path.is_file(), f"{relative} is missing; run ./smart-build menuconfig"
        assert path.read_text(encoding="utf-8") == text, (
            f"{relative} is stale; it is generated from boards/*/board.yaml"
        )


def test_generated_files_carry_do_not_edit_header():
    for relative, text in generate_board_kconfig_files(ROOT).items():
        assert text.startswith(GENERATED_HEADER), relative


def test_generated_board_kconfig_covers_board_yaml_data():
    files = generate_board_kconfig_files(ROOT)
    k230 = files["boards/k230/Kconfig"]
    assert 'default "k230"' in k230
    assert 'default "riscv64"' in k230
    assert 'default "k230"' in k230
    assert 'bool "K230"' in k230
    # K230 boot firmware is declarative board metadata, not an SDK path.
    assert "K230_SDK_ROOT" not in k230
    assert 'menu "K230 SDK"' not in k230

    vexpress = files["boards/qemu-vexpress-a9/Kconfig"]
    # Toolchain choice entries come from toolchain.versions in board.yaml.
    assert "config TOOLCHAIN_QEMU_VEXPRESS_A9_7_3_0" in vexpress
    assert "config TOOLCHAIN_QEMU_VEXPRESS_A9_12_2_0" in vexpress
    assert 'bool "GCC 7.3.0 (Env SDK)"' in vexpress
    assert 'bool "GCC 12.2.0"' in vexpress
    # QEMU boards have no backend fragment.
    assert "K230_SDK_ROOT" not in vexpress


def test_boards_index_lists_all_boards_with_default():
    index = generate_board_kconfig_files(ROOT)["boards/Kconfig"]
    for name in (
        "k230",
        "qemu-vexpress-a9",
        "qemu-virt-aarch64",
        "qemu-virt-riscv64",
    ):
        assert f'source "boards/{name}/Kconfig"' in index
    assert "default MACHINE_QEMU_VIRT_AARCH64" in index


def test_new_board_appears_in_generated_kconfigs(tmp_path):
    # Adding a board is boards/<name>/board.yaml only; the generated Kconfigs
    # pick it up without touching src/smart_build.
    for name in ("alpha", "beta"):
        board = tmp_path / "boards" / name
        board.mkdir(parents=True)
        (board / "board.yaml").write_text(
            f"""schema_version: 1
kind: board
name: {name}
version: 0.1.0
arch: riscv64
bsp: qemu-virt64-riscv
kernel_defconfig: kernel_defconfig
toolchain:
  package: riscv64-linux-musleabi-gcc-latest
  version: 12.2.0
  target: riscv64-linux-musleabi
  prefix: riscv64-linux-musleabi-
""",
            encoding="utf-8",
        )

    files = generate_board_kconfig_files(tmp_path)

    assert set(files) == {
        "boards/Kconfig",
        "boards/alpha/Kconfig",
        "boards/beta/Kconfig",
    }
    index = files["boards/Kconfig"]
    assert 'source "boards/alpha/Kconfig"' in index
    assert 'source "boards/beta/Kconfig"' in index
    # No DEFAULT_MACHINE board here: the first sorted board becomes default.
    assert "default MACHINE_ALPHA" in index
    assert "config MACHINE_ALPHA" in files["boards/alpha/Kconfig"]
