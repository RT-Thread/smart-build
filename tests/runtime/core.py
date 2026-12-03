"""QEMU lifecycle, serial actions, independent observation and evidence."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import time
import tty
from datetime import datetime, timezone
from pathlib import Path

try:
    import pexpect
except ImportError:
    pexpect = None

from smart_build.domains.qemu import qemu_command
from smart_build.domains.toolchain import resolve_toolchain
from smart_build.machines import load_machine

from .fixtures import create_archive
from .terminal import Terminal, key_bytes, mouse_bytes, render


ROOT = Path(__file__).resolve().parents[2]
GUEST_ROOT = "/tmp/sbuild-tui"
KERNEL_FAILURE = re.compile(rb"assertion failed|rt_aspace_fault_try_fix|Unhandle Execption|Unhandled Exception")
KERNEL_FATAL = re.compile(rb"assertion failed|Unhandle Execption|Unhandled Exception")
USER_FAULT = re.compile(rb"User (?:prefetch|data) abort|user fault! pc =")


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def json_write(path: Path, value) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


class Blocked(Exception):
    pass


class Console:
    def __init__(self, child, terminal: Terminal, directory: Path, interval: float = 0.008):
        self.child, self.terminal, self.directory = child, terminal, directory
        self.interval = interval
        self.raw = bytearray()
        self.output = (directory / "serial.bin").open("wb")
        self.events = (directory / "events.jsonl").open("w", encoding="utf-8")
        self.started = time.monotonic()
        self.number = 0
        self.allow_user_fault = False
        self.failed = False
        self.failure_window = bytearray()

    def event(self, kind, **values):
        self.events.write(json.dumps({"time": time.monotonic() - self.started,
                                      "kind": kind, **values}, ensure_ascii=False) + "\n")
        self.events.flush()

    def send(self, data: bytes, kind="input"):
        self.event(kind, base64=base64.b64encode(data).decode(), bytes=len(data))
        self.child.send(data)

    def pump(self, duration=0.05):
        end = time.monotonic() + duration
        while time.monotonic() < end:
            try:
                data = self.child.read_nonblocking(65536, timeout=min(0.03, max(end - time.monotonic(), 0)))
            except pexpect.TIMEOUT:
                continue
            except pexpect.EOF as exc:
                raise RuntimeError("QEMU serial closed") from exc
            self.raw.extend(data)
            self.output.write(data)
            self.output.flush()
            self.failure_window.extend(data)
            if len(self.failure_window) > 4096:
                del self.failure_window[:-4096]
            for reply in self.terminal.feed(data):
                self.send(reply, "terminal-reply")
            window = bytes(self.failure_window)
            user_fault_seen = USER_FAULT.search(window)
            if self.allow_user_fault and user_fault_seen:
                kernel_failure = KERNEL_FATAL.search(window)
            else:
                kernel_failure = KERNEL_FAILURE.search(window)
            if (kernel_failure or
                    (not self.allow_user_fault and user_fault_seen)):
                self.failed = True
                raise AssertionError("kernel failure marker in serial output")

    def clear_failure_window(self):
        """Forget an intentionally observed fault before continuing the run."""
        self.failure_window.clear()

    def settle(self, timeout=3.0, quiet=0.15):
        end = time.monotonic() + timeout
        changed = time.monotonic()
        length = len(self.raw)
        while time.monotonic() < end:
            self.pump(0.03)
            if len(self.raw) != length:
                changed, length = time.monotonic(), len(self.raw)
            if time.monotonic() - changed >= quiet:
                return

    def type(self, text: str | bytes):
        data = text.encode() if isinstance(text, str) else text
        self.event("type", bytes=len(data), interval=self.interval)
        for byte in data:
            self.send(bytes([byte]))
            self.pump(self.interval)

    def key(self, name, count=1):
        self.event("key-action", name=name, count=count)
        for _ in range(count):
            modes = self.screen()["modes"]
            self.send(key_bytes(name, modes.get("applicationCursorKeysMode", False)), "key")
            self.pump(0.03)

    def mouse(self, x, y, button=0, *, release=False, motion=False, sgr=None):
        modes = self.screen()["modes"]
        if modes["mouseTrackingMode"] == "none":
            raise AssertionError("application has not enabled mouse tracking")
        if sgr is None:
            sgr = modes["sgrMouse"]
        self.send(mouse_bytes(x, y, button, release=release, motion=motion,
                              sgr=sgr), "mouse")
        self.pump(0.04)

    def click(self, x, y, button=0, *, sgr=None):
        self.mouse(x, y, button, sgr=sgr)
        self.mouse(x, y, button, release=True, sgr=sgr)
        self.settle()

    def double_click(self, x, y, button=0, *, sgr=None):
        # Keep both presses inside MC's double_click_speed window.  Calling
        # click() twice would settle after the first release and can turn the
        # second press into an ordinary selection.
        for _ in range(2):
            self.mouse(x, y, button, sgr=sgr)
            self.mouse(x, y, button, release=True, sgr=sgr)
        self.settle()

    def drag(self, start, end, *, sgr=None):
        self.mouse(*start, sgr=sgr)
        x0, y0 = start
        x1, y1 = end
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for index in range(1, steps + 1):
            self.mouse(round(x0 + (x1 - x0) * index / steps),
                       round(y0 + (y1 - y0) * index / steps), motion=True, sgr=sgr)
        self.mouse(*end, release=True, sgr=sgr)
        self.settle()

    def screen(self):
        return self.terminal.snapshot()

    def text(self):
        return "\n".join(self.screen()["lines"])

    def wait(self, expected, timeout=10, quiet=0.15):
        predicate = expected if callable(expected) else lambda screen: expected in "\n".join(screen["lines"])
        end = time.monotonic() + timeout
        matched_at = None
        length = len(self.raw)
        while time.monotonic() < end:
            self.pump(0.04)
            screen = self.screen()
            if predicate(screen):
                if matched_at is None or len(self.raw) != length:
                    matched_at = time.monotonic()
                if time.monotonic() - matched_at >= quiet:
                    return screen
            else:
                matched_at = None
            length = len(self.raw)
        self.checkpoint("timeout")
        raise AssertionError(f"screen condition not met after {timeout}s: {expected!r}")

    def checkpoint(self, label):
        self.number += 1
        label = re.sub(r"[^A-Za-z0-9_.-]", "_", label)
        stem = f"{self.number:04d}-{label}"
        screen = self.screen()
        json_write(self.directory / (stem + ".json"), screen)
        render(screen, self.directory / (stem + ".png"))
        self.event("checkpoint", stem=stem)
        return screen

    def wait_raw(self, pattern, start=0, timeout=10):
        expression = re.compile(pattern)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.pump(0.04)
            match = expression.search(self.raw, start)
            if match:
                return match
        self.checkpoint("raw-timeout")
        raise AssertionError(f"serial output condition not met after {timeout}s: {pattern!r}")

    def shell(self, command, timeout=30):
        marker = f"__TUI_{time.monotonic_ns():x}"
        start = len(self.raw)
        self.type(command + f"; printf '\\n{marker}:%s\\n' $?\r")
        pattern = re.compile(rb"\r*\n" + marker.encode() + rb":(\d+)\r*\n")
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.pump(0.05)
            match = pattern.search(self.raw, start)
            if match:
                if match[1] != b"0":
                    raise AssertionError(f"serial command failed: {command}; {self.raw[start:][-1500:]!r}")
                self.settle()
                return bytes(self.raw[start:match.start()])
        raise AssertionError(f"serial command timeout: {command}")

    def close(self):
        self.output.close()
        self.events.close()


class Guest:
    def __init__(self, port: int, console: Console):
        self.port, self.console = port, console

    def command(self, command, timeout=30, check=True) -> bytes:
        if "\n" in command or len(command.encode()) >= 8191:
            raise ValueError("control command must fit one protocol line")
        self.console.event("control", command=command)
        with socket.create_connection(("127.0.0.1", self.port), timeout=3) as connection:
            connection.sendall(command.encode() + b"\n")
            connection.setblocking(False)
            end, response = time.monotonic() + timeout, bytearray()
            length, status, header = None, None, None
            while time.monotonic() < end:
                self.console.pump(0.01)
                try:
                    data = connection.recv(65536)
                except BlockingIOError:
                    continue
                if not data:
                    break
                response.extend(data)
                if header is None and b"\n" in response:
                    header, _ = response.split(b"\n", 1)
                    status, length = map(int, header.split())
                if header is not None and len(response) >= len(header) + 1 + length:
                    output = bytes(response[len(header) + 1:])
                    self.console.event("control-result", status=status,
                                       base64=base64.b64encode(output).decode())
                    self.last_status = status
                    if status and check:
                        raise AssertionError(f"control command exited {status}: {command}; {output[-1000:]!r}")
                    return output
            raise RuntimeError(f"control channel incomplete or timed out: {command}; {response[-200:]!r}")

    def read(self, path):
        return self.command("cat " + shlex.quote(path))

    def equal(self, path, expected: bytes):
        actual = self.read(path)
        self.console.event("file-assertion", path=path, expected_sha256=hashlib.sha256(expected).hexdigest(),
                           actual_sha256=hashlib.sha256(actual).hexdigest(), equal=actual == expected)
        if actual != expected:
            raise AssertionError(f"file mismatch {path}: expected {expected[:200]!r}, got {actual[:200]!r}")

    def resize(self, cols, rows):
        self.console.terminal.resize(cols, rows)
        result = self.command(f"/usr/bin/sbuild-tui-probe size /dev/ttyS0 {rows} {cols}")
        if f"rows={rows} cols={cols}".encode() not in result:
            raise AssertionError(f"TTY size mismatch: {result!r}")
        self.console.settle()
        self.console.event("resize-explicit", cols=cols, rows=rows)


def _port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class QemuRun:
    def __init__(self, machine="qemu-virt-riscv64", cols=120, rows=40, run_id=None):
        self.machine = load_machine(ROOT, machine)
        self.run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", self.run_id):
            raise ValueError("unsafe run ID")
        self.directory = ROOT / "build" / machine / "logs" / "tui-tests" / self.run_id
        self.cols, self.rows = cols, rows
        self.child = self.console = self.terminal = None

    def __enter__(self):
        if pexpect is None:
            raise Blocked("install tests/runtime/requirements.txt before running QEMU tests")
        self.directory.mkdir(parents=True, exist_ok=False)
        images = ROOT / "build" / self.machine.name / "images"
        image = self.directory / "rootfs.img"
        kernel = images / "rtthread.bin"
        identity = {"machine": self.machine.name, "kernel_sha256": digest(kernel),
                    "rootfs_sha256": digest(images / "rootfs.img"),
                    "rtthread_path": str((ROOT / "rt-thread").resolve()), "run_id": self.run_id,
                    "display_baseline": "not human-approved", "resize": "explicit TTY ioctl notification"}
        for label, args, cwd in (
            ("rtthread_commit", ["git", "rev-parse", "HEAD"], ROOT / "rt-thread"),
            ("rtthread_dirty", ["git", "status", "--short"], ROOT / "rt-thread"),
            ("workspace_dirty", ["git", "status", "--short"], ROOT),
            ("qemu_version", [self.machine.qemu_binary, "--version"], ROOT),
        ):
            identity[label] = subprocess.check_output(args, cwd=cwd, text=True)
        shutil.copyfile(images / "rootfs.img", image)
        archive = self.directory / "fixtures.tar"
        fixture_manifest = create_archive(archive)
        compiler = resolve_toolchain(machine=self.machine)
        binary = self.directory / "sbuild-tui-probe"
        subprocess.run([str(compiler.gcc), "-std=c89", "-Wall", "-Wextra", "-O2", "-static",
                        str(Path(__file__).with_name("probe.c")), "-o", str(binary)], check=True)
        identity["compiler"] = str(compiler.gcc)
        curses_binary = self.directory / "sbuild-curses-probe"
        curses = ROOT / "build" / self.machine.name / "staging/packages/ncurses/usr"
        subprocess.run([str(compiler.gcc), "-std=c89", "-Wall", "-Wextra", "-O2", "-static",
                        "-I" + str(curses / "include"),
                        str(Path(__file__).with_name("ncurses_probe.c")), str(curses / "lib/libncurses.a"),
                        "-o", str(curses_binary)], check=True)
        file_binary = self.directory / "sbuild-file-probe"
        subprocess.run([str(compiler.gcc), "-std=c89", "-Wall", "-Wextra", "-O2", "-static",
                        str(Path(__file__).with_name("file_probe.c")), "-o", str(file_binary)], check=True)
        for source, target in ((archive, "/usr/share/sbuild-fixtures.tar"), (binary, "/usr/bin/sbuild-tui-probe"),
                               (curses_binary, "/usr/bin/sbuild-curses-probe"),
                               (file_binary, "/usr/bin/file")):
            result = subprocess.run(["debugfs", "-w", "-R", f'write "{source}" "{target}"', str(image)],
                                    capture_output=True, text=True, check=True)
            if "Allocated inode" not in result.stdout:
                raise RuntimeError(f"fixture injection failed: {result.stdout} {result.stderr}")
        for name in ("sbuild-tui-probe", "sbuild-curses-probe", "file"):
            subprocess.run(["debugfs", "-w", "-R", f"set_inode_field /usr/bin/{name} mode 0100755", str(image)],
                           capture_output=True, check=True)
        port = _port()
        command = qemu_command(self.machine)
        memory = os.environ.get("SBUILD_QEMU_MEMORY")
        if memory:
            if not re.fullmatch(r"[1-9][0-9]*(?:[KMG])?", memory):
                raise ValueError("SBUILD_QEMU_MEMORY must be a positive QEMU memory size")
            try:
                memory_index = command.index("-m")
            except ValueError as exc:
                raise RuntimeError("QEMU command has no -m option") from exc
            command[memory_index + 1] = memory
            identity["qemu_memory_override"] = memory
        for index, argument in enumerate(command):
            if argument == "images/rtthread.bin":
                command[index] = str(kernel)
            elif "${ROOTFS_IMAGE}" in argument:
                command[index] = argument.replace("images/${ROOTFS_IMAGE}", str(image))
            elif argument == "mon:stdio":
                command[index] = "stdio"
            elif argument == "-nographic":
                command[index] = "-display"
                command.insert(index + 1, "none")
                break
        # The preceding insertion changes indices; apply remaining replacements independently.
        command = [value.replace("images/${ROOTFS_IMAGE}", str(image)).replace("mon:stdio", "stdio") for value in command]
        command = [re.sub(r"hostfwd=tcp::\d+-:22", f"hostfwd=tcp:127.0.0.1:{port}-:9999", value) for value in command]
        command += ["-monitor", "none"]
        identity["qemu_command"] = command
        json_write(self.directory / "environment.json", identity)
        try:
            self.terminal = Terminal(self.cols, self.rows)
            self.child = pexpect.spawn(command[0], command[1:], encoding=None, timeout=45)
            self.child.delaybeforesend = 0
            tty.setraw(self.child.child_fd)
            self.console = Console(self.child, self.terminal, self.directory)
            self.console.wait("/ #", timeout=45)
            self.console.shell("printf 'SERIAL_READY\\n'")
            self.console.shell(f"mkdir -p {GUEST_ROOT}")
            self.console.event("fixture-preparation", timeout=120, entries=len(fixture_manifest))
            self.console.shell(f"tar xf /usr/share/sbuild-fixtures.tar -C {GUEST_ROOT}", timeout=120)
            self.console.shell(f"export HOME={GUEST_ROOT}/home TERM=xterm-256color LC_ALL=C; cd {GUEST_ROOT}")
            self.console.shell("(/usr/bin/sbuild-tui-probe serve 9999 >/tmp/sbuild-tui-probe.log 2>&1 &)")
            self.guest = Guest(port, self.console)
            self.guest.command("printf CONTROL_READY")
            keys = [f"f{number}" for number in range(1, 11)] + [
                "up", "down", "left", "right", "home", "end", "pageup", "pagedown",
                "insert", "delete", "backspace", "ctrl-home", "ctrl-end", "ctrl-c", "ctrl-space",
                "alt-l"]
            mode = self.console.screen()["modes"].get("applicationCursorKeysMode", False)
            expected_input = b"".join(key_bytes(name, mode) for name in keys)
            start = len(self.console.raw)
            self.console.type(f"/usr/bin/sbuild-tui-probe input {GUEST_ROOT}/input.bin {len(expected_input)}; "
                              "printf '\\n__INPUT_FINISHED:%s\\n' $?\r")
            self.console.wait("PROBE_INPUT_READY")
            for name in keys:
                self.console.key(name)
            self.console.wait_raw(rb"\r*\n__INPUT_FINISHED:0\r*\n", start)
            self.guest.equal(GUEST_ROOT + "/input.bin", expected_input)
            checks = self.guest.command(f"cd {GUEST_ROOT}; sha256sum -c .fixture-sha256", timeout=120)
            (self.directory / "fixture-checks.txt").write_bytes(checks)
            expected_mtime = fixture_manifest["left/alpha.txt"]["mtime"]
            actual_mtime = int(self.guest.command(f"stat -c %Y {GUEST_ROOT}/left/alpha.txt").strip())
            if actual_mtime != expected_mtime:
                raise AssertionError(f"fixture mtime was not preserved: {actual_mtime} != {expected_mtime}")
            self.guest.resize(self.cols, self.rows)
            json_write(self.directory / "preflight.json", {
                "versions": self.guest.command("tmux -V; mc --version; busybox | head -1; file -z /tmp/sbuild-tui/left/alpha.txt; /usr/bin/file --popen probe").decode(errors="replace"),
                "mounts": self.guest.read("/proc/mounts").decode(errors="replace"),
                "processes": self.guest.command("ps").decode(errors="replace"),
                "memory": self.guest.command("free; cat /proc/meminfo").decode(errors="replace"),
                "tty": self.guest.command("/usr/bin/sbuild-tui-probe get /dev/ttyS0").decode(),
            })
            self.console.checkpoint("boot-ready")
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_):
        if self.console:
            try:
                self.console.checkpoint("final")
            except Exception:
                pass
        if self.child:
            self.child.terminate(force=False)
            if self.child.isalive():
                self.child.terminate(force=True)
            self.child.close()
        if self.console:
            self.console.close()
        if self.terminal:
            self.terminal.close()

    def fault_probe(self):
        start = len(self.console.raw)
        self.console.event("expected-user-fault-start")
        self.console.allow_user_fault = True
        try:
            self.guest.command("/usr/bin/sbuild-tui-probe fault", check=False)
            status = self.guest.last_status
            assert status != 0, "null access unexpectedly succeeded"
            output = bytes(self.console.raw[start:])
            assert b"user fault! pc =" in output
            assert b"assertion failed" not in output
            self.guest.command("printf CONTROL_SURVIVED_USER_FAULT")
            self.console.shell("printf 'SHELL_SURVIVED_USER_FAULT\\n'")
            json_write(self.directory / "fault-probe.json", {"status": "PASS", "child_exit": status,
                       "claim": "fatal user fault cleanup preserves kernel and other processes"})
        finally:
            self.console.allow_user_fault = False
            self.console.clear_failure_window()
            self.console.event("expected-user-fault-end")

    def input_probe(self):
        for keypad in (0, 1):
            path = f"{GUEST_ROOT}/curses-{keypad}.txt"
            self.console.type(f"/usr/bin/sbuild-curses-probe {path} {keypad}\r")
            self.console.wait("CURSES_INPUT_READY")
            self.console.type("HEAD_0123456789abcdefghijklmnopqrstuvwxyz")
            for key in ("home", "end", "ctrl-home", "ctrl-end", "f3", "f4", "f5", "f6", "f10"):
                self.console.key(key)
            self.console.key("ctrl-d")
            self.console.wait(lambda screen: screen["buffer"] == "normal")
            result = self.guest.read(path)
            (self.directory / f"curses-{keypad}.txt").write_bytes(result)
            self.console.checkpoint(f"curses-{keypad}-probe")
            observed = [int(line.split(b":", 1)[0]) for line in result.splitlines()]
            expected = list(b"HEAD_0123456789abcdefghijklmnopqrstuvwxyz")
            assert observed[:len(expected)] == expected, f"ncurses keypad={keypad} input loss: {observed!r}"
