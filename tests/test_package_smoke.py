from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest


def load_runner():
    pytest.importorskip("pexpect")
    path = Path(__file__).parent / "qemu" / "package_smoke.py"
    spec = spec_from_file_location("package_smoke", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_package_smoke_loads_all_package_owned_cases():
    module = load_runner()
    assert module.PACKAGES == ("busybox", "tmux", "mc", "quickjs")
    for package in module.PACKAGES:
        cases = module.load_cases(package)
        assert cases
        assert len({name for name, _ in cases}) == len(cases)
        assert all(callable(check) for _, check in cases)


@pytest.mark.parametrize("status", [0, 1])
def test_package_smoke_preserves_original_image_and_cleans_copy(tmp_path, monkeypatch, status):
    module = load_runner()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    machine_dir = tmp_path / "build" / "test-machine"
    images = machine_dir / "images"
    images.mkdir(parents=True)
    image = images / "rootfs.img"
    image.write_bytes(b"original image")
    (images / "rtthread.bin").write_bytes(b"kernel")
    launcher = machine_dir / "run_qemu_nographic.sh"
    launcher.write_text("#!/bin/sh\n", encoding="utf-8")
    launcher.chmod(0o755)
    run_directories = []

    def run_guest(run_launcher, image_name, timeout, log_path, selected):
        run_dir = run_launcher.parent
        run_directories.append(run_dir)
        assert run_dir != machine_dir
        assert run_launcher.read_bytes() == launcher.read_bytes()
        assert run_launcher.stat().st_mode & 0o111
        assert (run_dir / "images" / "rtthread.bin").read_bytes() == b"kernel"
        copy = run_dir / "images" / image_name
        assert copy.read_bytes() == image.read_bytes()
        copy.write_bytes(b"guest changes")
        return status

    monkeypatch.setattr(module, "_run_guest", run_guest)
    assert module.run("test-machine", 45, machine_dir / "logs" / "smoke.log", []) == status
    assert image.read_bytes() == b"original image"
    assert all(not directory.exists() for directory in run_directories)


def test_quickjs_promise_case_requires_callback_output():
    module = load_runner()
    check = dict(module.load_cases("quickjs"))["promises"]

    class Shell:
        def command(self, command):
            return command + "\r\n"

    with pytest.raises(AssertionError, match="callback did not run"):
        check(Shell())


def test_interactive_waits_for_ui_before_sending_keys(monkeypatch):
    module = load_runner()
    events = []

    class Child:
        def expect(self, pattern, timeout):
            events.append(("ready", pattern))

        def send(self, text):
            events.append(("key", text))

    shell = module.QemuShell(Child())
    monkeypatch.setattr(shell, "_start", lambda command: "marker")
    monkeypatch.setattr(shell, "_finish", lambda marker, timeout: "done")
    monkeypatch.setattr(module.time, "sleep", lambda pause: events.append(("pause", pause)))
    assert shell.interactive("mc", "Quit", ("\x1b[21~",), pause=1) == "done"
    assert events == [("ready", "Quit"), ("pause", 1), ("key", "\x1b[21~"), ("pause", 1)]
