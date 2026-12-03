#!/usr/bin/env python3
"""Run package-owned runtime checks on a QEMU RT-Thread Smart image."""

from __future__ import annotations

import argparse
import importlib.util
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

try:
    import pexpect
except ImportError as exc:
    raise SystemExit("pexpect is required: python -m pip install pexpect") from exc


PROMPT = re.compile(r"(?:msh />|/ #)\s*")
DEFAULT_MACHINE = "qemu-virt-riscv64"
PACKAGES = ("busybox", "tmux", "mc", "quickjs")
ROOT = Path(__file__).resolve().parents[2]


class QemuShell:
    def __init__(self, child: pexpect.spawn):
        self.child = child
        self.sequence = 0
        self.at_prompt = True

    def _start(self, command: str) -> str:
        self.sequence += 1
        marker = f"SBUILD_TEST_{self.sequence}_STATUS"
        self.at_prompt = False
        self._send_line(f"{command}; echo {marker}:$?")
        return marker

    def _finish(self, marker: str, timeout: float) -> str:
        self.child.expect(re.compile(r"\r+\n" + marker + r":([0-9]+)\r+\n"), timeout=timeout)
        output = self.child.before
        status = int(self.child.match.group(1))
        self.child.expect(PROMPT, timeout=timeout)
        self.at_prompt = True
        if status != 0:
            raise AssertionError(f"guest command exited {status}; output={output[-500:]!r}")
        return output

    def command(self, command: str, timeout: float = 10) -> str:
        return self._finish(self._start(command), timeout)

    def interactive(
        self, command: str, ready: str, keys: tuple[str, ...],
        timeout: float = 15, pause: float = 0.6,
    ) -> str:
        marker = self._start(command)
        self.child.expect(ready, timeout=timeout)
        time.sleep(pause)
        for key in keys:
            if key.startswith("\x1b"):
                self.child.send(key)
            else:
                for char in key:
                    self.child.send(char)
                    time.sleep(0.008)
            time.sleep(pause)
        return self._finish(marker, timeout)

    def _send_line(self, line: str) -> None:
        # QEMU's RT-Thread UART ring buffer loses characters in long writes.
        for char in line:
            self.child.send(char)
            time.sleep(0.008)
        self.child.send("\r")

    def close(self) -> None:
        if self.child.isalive():
            self.child.sendcontrol("a")
            self.child.sendcontrol("x")
            try:
                self.child.expect(pexpect.EOF, timeout=5)
            except pexpect.TIMEOUT:
                self.child.terminate(force=True)


def load_cases(package: str):
    path = ROOT / "packages" / package / "tests" / "runtime.py"
    spec = importlib.util.spec_from_file_location(f"{package}_runtime_tests", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load runtime tests: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CASES


def run(machine: str, timeout: float, log_path: Path, selected: list[tuple]) -> int:
    machine_dir = ROOT / "build" / machine
    launcher = machine_dir / "run_qemu_nographic.sh"
    image = machine_dir / "images" / "rootfs.img"
    if not launcher.is_file() or not image.is_file():
        print("missing QEMU artifacts; run build all first", file=sys.stderr)
        return 2

    log_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="package-smoke-", dir=machine_dir) as temporary:
        run_dir = Path(temporary)
        (run_dir / "images").mkdir()
        (run_dir / "images" / "rtthread.bin").symlink_to(machine_dir / "images" / "rtthread.bin")
        shutil.copy2(image, run_dir / "images" / image.name)
        run_launcher = run_dir / launcher.name
        shutil.copy2(launcher, run_launcher)
        return _run_guest(run_launcher, image.name, timeout, log_path, selected)


def _run_guest(launcher: Path, image: str, timeout: float, log_path: Path, selected: list[tuple]) -> int:
    with log_path.open("w", encoding="utf-8") as log:
        child = pexpect.spawn(
            str(launcher),
            [image],
            cwd=str(launcher.parent),
            encoding="utf-8",
            timeout=timeout,
        )
        child.delaybeforesend = 0
        child.logfile = log
        shell = QemuShell(child)
        try:
            child.expect("/ # ", timeout=timeout)
            print("boot: pass", flush=True)
            for package, name, check in selected:
                check(shell)
                print(f"{package}/{name}: pass", flush=True)
        except (AssertionError, pexpect.ExceptionPexpect, OSError) as exc:
            print(f"FAIL: {exc}; log={log_path}", file=sys.stderr)
            return 1
        finally:
            shell.close()
    print(f"package smoke: pass log={log_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--machine", default=DEFAULT_MACHINE)
    parser.add_argument("--timeout", type=float, default=45)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--package", action="append", choices=PACKAGES)
    parser.add_argument("--case", action="append", help="run package/case only; repeatable")
    parser.add_argument("--list", action="store_true", help="list package-owned cases")
    args = parser.parse_args()
    selected = [
        (package, name, check)
        for package in (args.package or PACKAGES)
        for name, check in load_cases(package)
    ]
    if args.list:
        for package, name, _ in selected:
            print(f"{package}/{name}")
        return 0
    if args.case:
        unknown = set(args.case) - {f"{package}/{name}" for package, name, _ in selected}
        if unknown:
            parser.error(f"unknown case: {', '.join(sorted(unknown))}")
        selected = [
            (package, name, check)
            for package, name, check in selected
            if f"{package}/{name}" in args.case
        ]
    log = args.log or ROOT / "build" / args.machine / "logs" / "package-smoke.log"
    return run(args.machine, args.timeout, log, selected)


if __name__ == "__main__":
    raise SystemExit(main())
