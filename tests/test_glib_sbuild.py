from configparser import ConfigParser
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest


@pytest.mark.parametrize("cpu", ["riscv64", "aarch64", "arm"])
def test_glib_cross_file_matches_target_and_avoids_stub_pipe2(tmp_path, monkeypatch, cpu):
    script = Path(__file__).resolve().parents[1] / "packages/libglib2/sbuild.py"
    spec = spec_from_file_location("glib_sbuild", script)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("SOURCE", "WORK", "STAGE", "PACKAGES_STAGING"):
        directory = tmp_path / name.lower()
        directory.mkdir()
        monkeypatch.setenv("SMART_BUILD_" + name + "_DIR", str(directory))
    monkeypatch.setenv("SMART_BUILD_TOOLCHAIN_BIN", "/target/bin")
    monkeypatch.setenv("SMART_BUILD_CROSS_COMPILE", cpu + "-linux-musleabi-")
    monkeypatch.setenv("SMART_BUILD_TARGET", cpu + "-linux-musleabi")
    commands = []
    monkeypatch.setattr(module, "run", lambda command, **kwargs: commands.append(command))
    assert module.main() == 0
    cross = ConfigParser()
    cross.read(tmp_path / "work/meson-cross.txt")
    assert cross["host_machine"]["cpu_family"] == repr(cpu)
    assert cross["host_machine"]["cpu"] == repr(cpu)
    assert cross["properties"].getboolean("has_function_pipe2") is False
    assert commands[0][:2] == ["meson", "setup"]

