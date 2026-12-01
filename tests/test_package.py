from types import SimpleNamespace

from smart_build.domains.package import _build_commands


def test_generic_shared_library_link_uses_output_soname(tmp_path):
    toolchain = SimpleNamespace(
        gcc=tmp_path / "bin" / "gcc",
        bin_dir=tmp_path / "bin",
        prefix="riscv64-linux-musleabi-",
    )

    commands = _build_commands(
        toolchain,
        tmp_path / "source",
        tmp_path / "work",
        ["zlib.c"],
        "libz.a",
        "libz.so",
    )

    assert commands[-1] == [
        str(toolchain.gcc),
        "-shared",
        "-Wl,-soname,libz.so",
        "-o",
        str(tmp_path / "work" / "libz.so"),
        str(tmp_path / "work" / "zlib.o"),
    ]
