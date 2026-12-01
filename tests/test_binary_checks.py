import io
from types import SimpleNamespace

import pytest

from smart_build.domains.binary_checks import (
    verify_binary_architecture, verify_static_archive_architecture,
)
from smart_build.errors import SmartBuildError


def _toolchain(root):
    root.mkdir()
    for tool in ("readelf", "ar"):
        (root / f"cross-{tool}").write_text("fake tool")
    return SimpleNamespace(bin_dir=root, prefix="cross-", target="aarch64-linux-musleabi")


def test_shared_binary_checks_verify_architecture_and_force_c_locale(tmp_path):
    toolchain = _toolchain(tmp_path / "tools")
    binary = tmp_path / "binary"
    binary.write_bytes(b"\x7fELF\0\0\0\0")

    def runner(command, cwd, env):
        assert env["LC_ALL"] == env["LANG"] == "C"
        assert command[-2:] == ["-h", str(binary)]
        return SimpleNamespace(returncode=0, stdout="  Machine: AArch64\n")

    record = verify_binary_architecture(toolchain, binary, runner, tmp_path, {"LANG": "zh_CN"}, io.StringIO())
    assert record["status"] == "verified"
    assert record["actual_machine"] == "AArch64"


@pytest.mark.parametrize("code, output, message", [(0, "Machine: RISC-V", "expected AArch64"),
                                                 (1, "error", "exit code 1")])
def test_shared_binary_checks_reject_wrong_architecture_or_failed_tool(tmp_path, code, output, message):
    toolchain = _toolchain(tmp_path / "tools")
    binary = tmp_path / "binary"
    binary.write_bytes(b"\x7fELF\0\0\0\0")
    runner = lambda *args, **kwargs: SimpleNamespace(returncode=code, stdout=output)
    with pytest.raises(SmartBuildError, match=message):
        verify_binary_architecture(toolchain, binary, runner, tmp_path, {}, io.StringIO())


def test_shared_archive_checks_extract_then_inspect_first_member(tmp_path):
    toolchain = _toolchain(tmp_path / "tools")
    archive = tmp_path / "libexample.a"
    archive.write_bytes(b"!<arch>\n")
    calls = []

    def runner(command, cwd, env):
        calls.append(command[1])
        output = ""
        if command[1] == "t":
            output = "example.o\n"
        elif command[1] == "x":
            (cwd / "example.o").write_bytes(b"\x7fELF")
        elif command[1] == "-h":
            output = "Machine: AArch64\n"
        return SimpleNamespace(returncode=0, stdout=output)

    record = verify_static_archive_architecture(toolchain, archive, runner, tmp_path, {}, io.StringIO())
    assert calls == ["t", "x", "-h"]
    assert record["status"] == "verified"
    assert record["member"] == "example.o"
