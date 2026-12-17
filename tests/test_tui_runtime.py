import importlib.util
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest


RUNTIME = Path(__file__).parent / "runtime"
spec = importlib.util.spec_from_file_location("tui_runtime", RUNTIME / "__init__.py",
                                              submodule_search_locations=[str(RUNTIME)])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)

from tui_runtime.fixtures import contents, create_archive
from tui_runtime.terminal import Terminal, key_bytes, mouse_bytes, render
from tui_runtime.cases import CASES


HAS_TERMINAL = shutil.which("node") and (RUNTIME / "node_modules/@xterm/headless").is_dir()
HAS_RENDERER = importlib.util.find_spec("PIL") and Path(
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf").is_file()


@pytest.mark.skipif(not HAS_TERMINAL, reason="optional terminal dependencies not installed")
def test_terminal_size_response_and_fragmented_output():
    with Terminal(120, 40) as terminal:
        assert terminal.feed(b"\x1b[18") == []
        assert terminal.feed(b"t") == [b"\x1b[8;40;120t"]
        terminal.resize(80, 24)
        assert terminal.feed(b"\x1b[18t") == [b"\x1b[8;24;80t"]


@pytest.mark.skipif(not (HAS_TERMINAL and HAS_RENDERER), reason="optional terminal/renderer dependencies not installed")
def test_terminal_attributes_alternate_buffer_and_mouse(tmp_path):
    with Terminal(20, 6) as terminal:
        terminal.feed(b"MAIN\x1b[?1049h\x1b[H\x1b[31;44mRED\x1b[?1002h\x1b[?1006h")
        screen = terminal.snapshot()
        assert screen["buffer"] == "alternate"
        assert screen["lines"][0].startswith("RED")
        assert screen["cells"][0][0][2:4] == [1, 4]
        assert screen["modes"]["mouseTrackingMode"] == "drag"
        assert screen["modes"]["sgrMouse"] is True
        render(screen, tmp_path / "screen.png")
        assert (tmp_path / "screen.png").stat().st_size > 100
        terminal.feed(b"\x1b[?1049l\x1b[?1002l\x1b[?1006l")
        assert terminal.snapshot()["lines"][0].startswith("MAIN")
        assert terminal.snapshot()["modes"]["sgrMouse"] is False


def test_input_encodings():
    assert key_bytes("ctrl-b") == b"\x02"
    assert key_bytes("up", True) == b"\x1bOA"
    assert key_bytes("up", False) == b"\x1b[A"
    assert key_bytes("f13") == b"\x1b[25~"
    assert key_bytes("f17") == b"\x1b[31~"
    assert key_bytes("ctrl-insert") == b"\x1b[2;5~"
    assert key_bytes("alt-l") == b"\x1bl"
    assert mouse_bytes(120, 40) == b"\x1b[<0;120;40M"
    assert mouse_bytes(1, 2, release=True) == b"\x1b[<0;1;2m"
    assert mouse_bytes(1, 2, 64) == b"\x1b[<64;1;2M"
    assert mouse_bytes(1, 2, motion=True) == b"\x1b[<32;1;2M"
    assert mouse_bytes(1, 2, sgr=False) == b"\x1b[M !\""
    with pytest.raises(ValueError):
        mouse_bytes(224, 1, sgr=False)
    with pytest.raises(ValueError):
        key_bytes("invalid")


def test_catalogue_matches_all_approved_case_ids():
    # The approved-case plan is internal material and is not published with
    # the repository; keep the check active for local review worktrees.
    plan_path = RUNTIME.parents[1] / "documentation/plans/tui-runtime-validation-plan.md"
    if not plan_path.is_file():
        pytest.skip("requires the internal TUI validation plan")
    plan = plan_path.read_text()
    import re
    expected = set(re.findall(r"^\| ((?:TM|MC|ED|IN|ST)-\d+) \|", plan, re.MULTILINE))
    assert len(CASES) == 82
    assert set(CASES) == expected


def test_tmux_border_coordinates_are_one_based():
    from tui_runtime.tmux_cases import border
    from types import SimpleNamespace
    panes = [dict(window=0, x=0, y=1, width=52, height=14),
             dict(window=0, x=53, y=1, width=52, height=14),
             dict(window=0, x=0, y=16, width=52, height=16)]
    tmux = SimpleNamespace(panes=lambda: panes)
    assert border(tmux, True)[2] == (53, 3)
    assert border(tmux, False)[2] == (2, 16)


def test_fixture_archive_is_deterministic_and_complete(tmp_path):
    first, second = tmp_path / "one.tar", tmp_path / "two.tar"
    manifest = create_archive(first)
    assert create_archive(second) == manifest
    assert first.read_bytes() == second.read_bytes()
    assert len([name for name in manifest if name.startswith("list2048/")]) == 2048
    assert len(contents()["edit/large.txt"].splitlines()) == 10000
    assert len(contents()["edit/long.txt"].splitlines()[0]) == 4096
    with tarfile.open(first) as archive:
        assert archive.getmember("left/link.txt").issym()
        assert archive.getmember("left/hard.txt").islnk()
    assert json.loads(first.with_suffix(".json").read_text()) == manifest


def test_probe_compiles_with_host_posix_toolchain(tmp_path):
    if not shutil.which("cc"):
        pytest.skip("host C compiler unavailable")
    subprocess.run(["cc", "-std=c89", "-Wall", "-Wextra", "-Werror", str(RUNTIME / "probe.c"),
                    "-o", str(tmp_path / "probe")], check=True, capture_output=True)


def test_file_probe_compiles_with_host_posix_toolchain(tmp_path):
    if not shutil.which("cc"):
        pytest.skip("host C compiler unavailable")
    subprocess.run(["cc", "-std=c89", "-Wall", "-Wextra", "-Werror", str(RUNTIME / "file_probe.c"),
                    "-o", str(tmp_path / "file")], check=True, capture_output=True)


@pytest.mark.parametrize("message", [b"assertion failed", b"rt_aspace_fault_try_fix",
                                     b"Unhandle Execption", b"Unhandled Exception"])
@pytest.mark.parametrize("expected_user_fault", [False, True])
def test_kernel_failures_are_never_ignored_during_fault_probe(tmp_path, message, expected_user_fault):
    from types import SimpleNamespace
    from tui_runtime.core import Console
    child = SimpleNamespace(read_nonblocking=lambda *args, **kwargs: message)
    terminal = SimpleNamespace(feed=lambda data: [])
    console = Console(child, terminal, tmp_path)
    console.allow_user_fault = expected_user_fault
    try:
        with pytest.raises(AssertionError, match="kernel failure"):
            console.pump()
        assert console.failed
    finally:
        console.close()


def test_expected_fault_history_does_not_fail_the_next_command(tmp_path):
    pexpect = pytest.importorskip("pexpect")
    from types import SimpleNamespace
    from tui_runtime.core import Console

    chunks = iter((b"user fault! pc = 0x1\n", b"next command output\n"))
    def read_nonblocking(*args, **kwargs):
        try:
            return next(chunks)
        except StopIteration:
            raise pexpect.TIMEOUT("timeout")

    child = SimpleNamespace(read_nonblocking=read_nonblocking)
    terminal = SimpleNamespace(feed=lambda data: [])
    console = Console(child, terminal, tmp_path)
    try:
        console.allow_user_fault = True
        console.pump(0.01)
        console.allow_user_fault = False
        console.clear_failure_window()
        console.pump(0.01)
    finally:
        console.close()
