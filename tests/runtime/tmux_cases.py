"""Shared tmux scenario support; assertions use independent state and UART input."""

import contextlib
import json
import shlex
import time

from .cases import case
from .core import GUEST_ROOT


class Tmux:
    def __init__(self, run, identifier):
        self.run = run
        self.console, self.guest = run.console, run.guest
        self.path = f"{GUEST_ROOT}/{identifier}"
        self.socket = self.path + "/socket"
        self.base = "tmux -S " + self.socket
        self.guest.command(f"mkdir -p {self.path}/home")

    def command(self, command, **kwargs):
        parser = shlex.shlex(command, posix=True, punctuation_chars=";")
        parser.whitespace_split = True
        arguments = shlex.join(list(parser))
        return self.guest.command(f"HOME={self.path}/home {self.base} {arguments}", **kwargs)

    def create(self, panes=1, windows=1, cols=160, rows=50, mouse=True):
        self.guest.resize(cols, rows)
        self.command(f"-f /dev/null new-session -d -x {cols} -y {rows} -s test -n W0")
        self.command("set-option -g status-right ''; set-option -g status-left ''; "
                     "set-option -g pane-border-status top; set-option -g pane-border-format 'P#{pane_index}'")
        self.command(f"set-option -g mouse {'on' if mouse else 'off'}")
        for index in range(1, panes):
            self.command("split-window -d -t test:W0; select-layout -t test:W0 tiled")
        for index in range(1, windows):
            self.command(f"new-window -d -t test -n W{index}")
        self.command("select-window -t test:W0; select-pane -t test:W0.0")

    def attach(self):
        self.console.type(f"HOME={self.path}/home {self.base} attach -t test\r")
        self.console.wait(lambda s: s["buffer"] == "alternate")
        self.console.settle()

    def prefix(self, key):
        self.console.key("ctrl-b")
        self.console.key(key)
        self.console.settle()

    def panes(self):
        output = self.command("list-panes -a -F '#{pane_id}|#{window_index}|#{pane_index}|#{pane_left}|#{pane_top}|#{pane_width}|#{pane_height}|#{pane_active}|#{pane_tty}'")
        result = []
        for line in output.decode().strip().splitlines():
            identity, window, index, left, top, width, height, active, tty = line.split("|")
            result.append(dict(id=identity, window=int(window), index=int(index), x=int(left), y=int(top),
                               width=int(width), height=int(height), active=int(active), tty=tty))
        self.console.event("tmux-panes", panes=result)
        return result

    def active(self):
        output = self.command("display-message -p '#{window_index}:#{pane_index}'")
        return tuple(map(int, output.strip().split(b":")))

    def mark(self, name, text):
        self.console.type(f"printf '{text}\\n' >> {self.path}/{name}\r")
        self.console.wait(text)
        self.console.settle()

    def detach(self):
        self.prefix("d")
        self.console.wait(lambda s: s["buffer"] == "normal")

    def close(self):
        if self.console.failed:
            return
        self.command("kill-server", check=False)
        self.console.settle()


@contextlib.contextmanager
def session(run, identifier, **kwargs):
    tmux = Tmux(run, identifier)
    failed = False
    try:
        tmux.create(**kwargs)
        tmux.attach()
        yield tmux
    except BaseException:
        failed = True
        run.console.checkpoint(identifier + "-failure-before-cleanup")
        raise
    finally:
        try:
            tmux.close()
        except Exception as exc:
            run.console.event("cleanup-error", component="tmux", reason=str(exc))
            if not failed:
                raise


@case("TM-01")
def default_lifecycle(run):
    tmux = Tmux(run, "TM-01")
    try:
        run.console.type(f"HOME={tmux.path}/home {tmux.base} new-session -s test\r")
        run.console.wait(lambda s: s["buffer"] == "alternate")
        tmux.mark("default.txt", "DEFAULT_MARK")
        tmux.detach()
        run.guest.equal(tmux.path + "/default.txt", b"DEFAULT_MARK\n")
        tmux.attach()
        run.console.wait("DEFAULT_MARK")
        tmux.mark("default.txt", "ATTACHED_MARK")
        tmux.detach()
        run.guest.equal(tmux.path + "/default.txt", b"DEFAULT_MARK\nATTACHED_MARK\n")
    finally:
        tmux.close()
    run.console.shell("printf 'TTY_RESTORED\\n'")


@case("TM-02")
def eight_windows(run):
    with session(run, "TM-02", windows=8) as tmux:
        for index in range(8):
            tmux.prefix(str(index))
            assert tmux.active() == (index, 0)
            tmux.mark(f"w{index}", f"WINDOW_{index}_ONLY")
            run.console.checkpoint(f"TM-02-W{index}")
        for index in range(8):
            run.guest.equal(tmux.path + f"/w{index}", f"WINDOW_{index}_ONLY\n".encode())
        windows = tmux.command("list-windows -F '#{window_index}:#{window_name}'").decode().splitlines()
        assert windows == [f"{i}:W{i}" for i in range(8)], windows


@case("TM-03")
def keyboard_windows(run):
    with session(run, "TM-03", windows=8) as tmux:
        expected = {index: [] for index in range(8)}

        def verify(index, mark):
            assert tmux.active() == (index, 0)
            value = f"W{index}_{mark}"
            tmux.mark(f"w{index}", value)
            expected[index].append(value)

        for cycle in range(20):
            index = cycle % 8
            tmux.prefix(str(index))
            verify(index, f"NUMBER_{cycle}")
            tmux.prefix("n")
            verify((index + 1) % 8, f"NEXT_{cycle}")
            tmux.prefix("p")
            verify(index, f"PREVIOUS_{cycle}")
            tmux.prefix("l")
            verify((index + 1) % 8, f"LAST_{cycle}")
        tmux.prefix("w")
        run.console.wait("W0")
        run.console.checkpoint("TM-03-window-chooser")
        run.console.key("home")
        # The first tree row is the session, followed by its eight windows.
        run.console.key("down", 4)
        run.console.checkpoint("TM-03-chooser-selection")
        run.console.key("enter")
        run.console.settle()
        verify(3, "CHOOSER")
        for index, marks in expected.items():
            run.guest.equal(tmux.path + f"/w{index}", ("\n".join(marks) + "\n").encode())


@case("TM-04")
def mouse_windows(run):
    with session(run, "TM-04", windows=8) as tmux:
        for index in range(8):
            screen = run.console.screen()
            line = screen["lines"][-1]
            position = line.index(f"{index}:W{index}")
            run.console.click(position + 2, screen["rows"])
            assert tmux.active() == (index, 0)
            tmux.mark(f"w{index}", f"MOUSE_WINDOW_{index}")
        for index in range(8):
            run.guest.equal(tmux.path + f"/w{index}", f"MOUSE_WINDOW_{index}\n".encode())


def _check_geometry(tmux, count):
    panes = [pane for pane in tmux.panes() if pane["window"] == 0]
    assert len(panes) == count
    assert len({pane["id"] for pane in panes}) == count
    for pane in panes:
        assert pane["width"] >= 1 and pane["height"] >= 1
        result = tmux.guest.command(f"/usr/bin/sbuild-tui-probe get {pane['tty']}")
        assert f"rows={pane['height']} cols={pane['width']}".encode() in result, (pane, result)
        for other in panes:
            if pane is other:
                continue
            assert (pane["x"] + pane["width"] <= other["x"] or
                    other["x"] + other["width"] <= pane["x"] or
                    pane["y"] + pane["height"] <= other["y"] or
                    other["y"] + other["height"] <= pane["y"]), (pane, other)
    return panes


@case("TM-05")
def eight_panes(run):
    with session(run, "TM-05") as tmux:
        for index in range(1, 8):
            tmux.prefix('"')
            tmux.command("select-layout tiled")
            if index + 1 in (2, 4, 6, 8):
                _check_geometry(tmux, index + 1)
                run.console.checkpoint(f"TM-05-{index+1}-panes")
        for index in range(8):
            tmux.prefix("q")
            run.console.key(str(index))
            run.console.settle()
            assert tmux.active() == (0, index)
            tmux.mark(f"p{index}", f"PANE_{index}_READY")
        for index in range(8):
            run.guest.equal(tmux.path + f"/p{index}", f"PANE_{index}_READY\n".encode())


@case("TM-06")
def keyboard_panes(run):
    with session(run, "TM-06", panes=8) as tmux:
        expected = {index: [] for index in range(8)}

        def mark(index, value):
            assert tmux.active() == (0, index)
            tmux.mark(f"p{index}", value)
            expected[index].append(value)

        for index in range(8):
            if index:
                tmux.prefix("o")
            mark(index, f"ROTATE_{index}")
        for index in range(8):
            tmux.prefix("q")
            run.console.key(str(index))
            run.console.settle()
            mark(index, f"NUMBER_{index}")
        tmux.prefix(";")
        mark(6, "LAST_PANE")
        panes = {pane["index"]: pane for pane in tmux.panes()}
        for direction in ("left", "up", "right", "down"):
            before = tmux.active()[1]
            tmux.prefix(direction)
            after = tmux.active()[1]
            a, b = panes[before], panes[after]
            if direction in ("left", "right"):
                assert b["x"] != a["x"]
            else:
                assert b["y"] != a["y"]
            mark(after, "ARROW_" + direction)
        for index, values in expected.items():
            run.guest.equal(tmux.path + f"/p{index}", ("\n".join(values) + "\n").encode())


@case("TM-07")
def mouse_panes(run):
    with session(run, "TM-07", panes=8) as tmux:
        panes = _check_geometry(tmux, 8)
        for pane in panes:
            index = pane["index"]
            for suffix, x, y in (("BODY", pane["x"] + 3, pane["y"] + 3),
                                  ("BOTTOM", pane["x"] + pane["width"] - 1,
                                   pane["y"] + pane["height"])):
                run.console.click(x, y)
                assert tmux.active() == (0, index)
                tmux.mark(f"p{index}", f"MOUSE_{index}_{suffix}")
        for index in range(8):
            run.guest.equal(tmux.path + f"/p{index}", f"MOUSE_{index}_BODY\nMOUSE_{index}_BOTTOM\n".encode())


def border(tmux, vertical):
    panes = tmux.panes()
    for a in panes:
        for b in panes:
            if a["window"] != 0 or b["window"] != 0:
                continue
            if vertical and a["x"] + a["width"] + 1 == b["x"]:
                low, high = max(a["y"], b["y"]), min(a["y"] + a["height"], b["y"] + b["height"])
                if high - low >= 3:
                    return a, b, (b["x"], low + 2)
            if not vertical and a["y"] + a["height"] + 1 == b["y"]:
                low, high = max(a["x"], b["x"]), min(a["x"] + a["width"], b["x"] + b["width"])
                if high - low >= 3:
                    return a, b, (low + 2, b["y"])
    raise AssertionError(f"no {'vertical' if vertical else 'horizontal'} shared border: {panes}")


@case("TM-08")
def mouse_resize(run):
    with session(run, "TM-08", panes=8) as tmux:
        for vertical in (True, False):
            for index in range(10):
                a, b, start = border(tmux, vertical)
                delta = 1 if index % 2 == 0 else -1
                end = (start[0] + delta, start[1]) if vertical else (start[0], start[1] + delta)
                before = a["width"] if vertical else a["height"]
                run.console.drag(start, end)
                panes = _check_geometry(tmux, 8)
                after = next(pane for pane in panes if pane["id"] == a["id"])
                assert (after["width"] if vertical else after["height"]) == before + delta
                run.console.checkpoint(f"TM-08-{'vertical' if vertical else 'horizontal'}-{index}")


@case("TM-09")
def layouts(run):
    with session(run, "TM-09", panes=8, windows=2) as tmux:
        identities = {pane["id"] for pane in tmux.panes()}
        for layout in ("even-horizontal", "even-vertical", "main-horizontal", "main-vertical", "tiled"):
            tmux.command("select-layout " + layout)
            _check_geometry(tmux, 8)
            tmux.prefix("z")
            assert tmux.command("display-message -p '#{window_zoomed_flag}'").strip() == b"1"
            tmux.prefix("z")
            assert tmux.command("display-message -p '#{window_zoomed_flag}'").strip() == b"0"
        tmux.prefix("}")
        tmux.prefix("{")
        tmux.command("swap-pane -s test:W0.7 -t test:W1.0")
        tmux.command("swap-pane -s test:W0.6 -t test:W1.0; select-layout -t test:W0 tiled")
        assert {pane["id"] for pane in tmux.panes()} == identities


@case("TM-10")
def wheel_history(run):
    with session(run, "TM-10") as tmux:
        run.console.type("i=0; while [ $i -lt 200 ]; do printf 'HISTORY_%03d\\n' $i; i=$((i+1)); done\r")
        run.console.wait("HISTORY_199")
        before = run.console.text()
        for _ in range(12):
            run.console.mouse(20, 20, 64)
        run.console.settle()
        assert tmux.command("display-message -p '#{pane_in_mode}'").strip() == b"1"
        assert run.console.text() != before
        run.console.checkpoint("TM-10-history")
        run.console.key("q")
        run.console.settle()
        assert tmux.command("display-message -p '#{pane_in_mode}'").strip() == b"0"
        tmux.mark("after-wheel", "WHEEL_INPUT_OK")
        run.guest.equal(tmux.path + "/after-wheel", b"WHEEL_INPUT_OK\n")


@case("TM-11")
def mouse_modes(run):
    with session(run, "TM-11", panes=2, mouse=False) as tmux:
        run.console.settle()
        assert run.console.screen()["modes"]["mouseTrackingMode"] == "none"
        tmux.command("set-option -g mouse on")
        run.console.wait(lambda screen: screen["modes"]["mouseTrackingMode"] != "none")
        panes = _check_geometry(tmux, 2)
        run.console.click(panes[1]["x"] + 2, panes[1]["y"] + 2)
        assert tmux.active() == (0, panes[1]["index"])
        tmux.command("set-option -g mouse off")
        run.console.wait(lambda screen: screen["modes"]["mouseTrackingMode"] == "none")
        run.console.checkpoint("TM-11-mouse-off")


@case("TM-14")
def detach_eight_panes(run):
    with session(run, "TM-14", panes=8) as tmux:
        before = {pane["id"] for pane in tmux.panes()}
        for index in range(8):
            tmux.prefix("q")
            run.console.key(str(index))
            run.console.type(f"(sleep 2; printf 'BACKGROUND_{index}\\n' > {tmux.path}/p{index}) &\r")
            run.console.settle()
        run.console.pump(2.2)
        for index in range(8):
            run.guest.equal(tmux.path + f"/p{index}", f"BACKGROUND_{index}\n".encode())
        tmux.detach()
        tmux.attach()
        assert {pane["id"] for pane in tmux.panes()} == before
        for index in range(8):
            run.guest.equal(tmux.path + f"/p{index}", f"BACKGROUND_{index}\n".encode())
            tmux.prefix("q")
            run.console.key(str(index))
            tmux.mark(f"p{index}", f"AFTER_ATTACH_{index}")
            run.guest.equal(tmux.path + f"/p{index}", f"BACKGROUND_{index}\nAFTER_ATTACH_{index}\n".encode())


@case("TM-12")
def keyboard_copy(run):
    token = "COPY_TOKEN_0123456789"
    with session(run, "TM-12") as tmux:
        tmux.command("set-option -g mode-keys emacs")
        run.console.type(f"printf '{token}\\n'\r")
        run.console.wait(token)
        tmux.prefix("[")
        run.console.key("up")
        run.console.key("ctrl-a")
        run.console.key("ctrl-space")
        run.console.key("right", len(token))
        run.console.checkpoint("TM-12-keyboard-selection")
        run.console.key("ctrl-w")
        run.console.settle()
        tmux.command(f"save-buffer {tmux.path}/buffer")
        run.guest.equal(tmux.path + "/buffer", token.encode())
        run.console.type(f"cat > {tmux.path}/pasted\r")
        run.console.settle()
        tmux.prefix("]")
        run.console.key("enter")
        run.console.key("ctrl-d")
        run.console.settle()
        run.guest.equal(tmux.path + "/pasted", (token + "\n").encode())


@case("TM-13")
def output_responsiveness(run):
    with session(run, "TM-13", panes=8) as tmux:
        for index in (6, 7):
            tmux.prefix("q")
            run.console.key(str(index))
            run.console.type(f"i=0; while :; do echo SLOW{index}_$i; i=$((i+1)); sleep 1; done\r")
            run.console.settle()
        start = time.monotonic()
        for cycle in range(18):
            index = cycle % 6
            began = time.monotonic()
            tmux.prefix("q")
            run.console.key(str(index))
            tmux.mark(f"p{index}", f"RESPONSIVE_{cycle}")
            assert time.monotonic() - began < 10
        for index in range(6):
            expected = "".join(f"RESPONSIVE_{cycle}\n" for cycle in range(18) if cycle % 6 == index)
            run.guest.equal(tmux.path + f"/p{index}", expected.encode())
        for index in (6, 7):
            output = tmux.command(f"capture-pane -p -t test:W0.{index}")
            assert f"SLOW{index}_".encode() in output
            assert f"SLOW{13-index}_".encode() not in output
        run.console.event("interactive-output-duration", seconds=time.monotonic() - start)


@case("TM-15")
def object_termination(run):
    with session(run, "TM-15", panes=8, windows=2) as tmux:
        identities = {pane["id"] for pane in tmux.panes()}
        other = next(pane for pane in tmux.panes() if pane["window"] == 0 and pane["index"] == 7)
        tmux.command("kill-pane -t " + other["id"])
        assert {pane["id"] for pane in tmux.panes()} == identities - {other["id"]}
        active = next(pane for pane in tmux.panes() if pane["window"] == 0 and pane["active"])
        run.console.type("exit\r")
        run.console.settle()
        assert {pane["id"] for pane in tmux.panes()} == identities - {other["id"], active["id"]}
        tmux.prefix("1")
        run.console.type("exit\r")
        run.console.settle()
        assert all(pane["window"] == 0 for pane in tmux.panes())
        assert len(tmux.panes()) == 6
        tmux.mark("survivor", "SURVIVOR_AFTER_CLOSE")
        run.guest.equal(tmux.path + "/survivor", b"SURVIVOR_AFTER_CLOSE\n")


@case("TM-18")
def resource_limit(run):
    with session(run, "TM-18") as tmux:
        run.console.event("resource-before", processes=run.guest.command("ps").decode(errors="replace"))
        failed = None
        for index in range(1, 64):
            began = time.monotonic()
            output = tmux.command(f"new-window -d -t test -n LIMIT{index}", check=False, timeout=10)
            status = run.guest.last_status
            run.console.event("resource-step", count=index, status=status, seconds=time.monotonic() - began,
                              output=output.decode(errors="replace"))
            if status:
                failed = index
                assert output.strip(), "resource error has no diagnostic"
                break
        assert failed is not None, "declared test ceiling reached without exercising a resource limit"
        run.console.event("resource-at-limit", processes=run.guest.command("ps").decode(errors="replace"))
        tmux.command("kill-window -t test:LIMIT1")
        tmux.command("new-window -d -t test -n RECOVERED")
        tmux.prefix("0")
        tmux.mark("recovery", "RESOURCE_RECOVERED")
        run.guest.equal(tmux.path + "/recovery", b"RESOURCE_RECOVERED\n")


@case("TM-16")
def resize_chain(run):
    with session(run, "TM-16", panes=8) as tmux:
        for index in range(20):
            cols, rows = ((80, 24), (120, 40), (160, 50))[index % 3]
            run.guest.resize(cols, rows)
            actual = tmux.command("list-clients -F '#{client_width} #{client_height}'").strip()
            assert actual == f"{cols} {rows}".encode(), actual
            _check_geometry(tmux, 8)
            run.console.checkpoint(f"TM-16-{index}-{cols}x{rows}")


@case("TM-17")
def signal_isolation(run):
    with session(run, "TM-17", panes=8) as tmux:
        tmux.prefix("q")
        run.console.key("1")
        run.console.type(f"sleep 60; printf 'BAD_SIGNAL\\n' > {tmux.path}/should-not-exist\r")
        run.console.settle()
        run.console.key("ctrl-c")
        run.console.settle()
        tmux.mark("signal", "FOREGROUND_RECOVERED")
        run.guest.equal(tmux.path + "/signal", b"FOREGROUND_RECOVERED\n")
        run.guest.command("test ! -e " + tmux.path + "/should-not-exist")
        assert len(tmux.panes()) == 8
        for index in (0, 2, 7):
            tmux.prefix("q")
            run.console.key(str(index))
            tmux.mark(f"survivor{index}", f"SURVIVED_{index}")
            run.guest.equal(tmux.path + f"/survivor{index}", f"SURVIVED_{index}\n".encode())
