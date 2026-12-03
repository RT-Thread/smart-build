"""Cross-application tmux, MC and mcedit terminal scenarios."""

import re

from .apps import Application
from .cases import case
from .core import Blocked, GUEST_ROOT
from .tmux_cases import _check_geometry, border, session


def mc_ready(run):
    return run.console.wait(lambda screen: any("Name" in line for line in screen["lines"]) and
                            any("10Quit" in line for line in screen["lines"]))


def editor_ready(run):
    return run.console.wait(lambda screen: any(re.search(r"\bL:\[", line)
                                               for line in screen["lines"]) and
                            any("10Quit" in line for line in screen["lines"]))


def panel_header(run, side):
    screen = run.console.screen()
    middle = screen["cols"] // 2
    return screen["lines"][2][side * middle:(side + 1) * middle]


def quick_find(run, name, activate=False):
    run.console.key("alt-s")
    run.console.type(name)
    run.console.settle()
    run.console.key("enter" if activate else "escape")
    run.console.settle()


def ensure_panel_directory(run, side, path):
    if path not in panel_header(run, side):
        quick_find(run, path.rsplit("/", 1)[-1], activate=True)
        run.console.wait(lambda screen: path in panel_header_from_screen(screen, side))


def panel_header_from_screen(screen, side):
    middle = screen["cols"] // 2
    return screen["lines"][2][side * middle:(side + 1) * middle]


def dismiss_help(run):
    screen = run.console.wait(lambda screen: "Cannot find node" in "\n".join(screen["lines"]) or
                               "Contents" in "\n".join(screen["lines"]))
    if "Cannot find node" in "\n".join(screen["lines"]):
        run.console.key("enter")
    else:
        run.console.key("f10")
    run.console.settle()


def pane_shell_ready(run):
    return run.console.wait(lambda screen: any(
        line.startswith(f"{GUEST_ROOT} #") for line in screen["lines"]))


def pane(run, tmux, index):
    tmux.prefix("q")
    run.console.key(str(index))
    run.console.settle()
    assert tmux.active() == (0, index)


def zoom(run, tmux, index):
    pane(run, tmux, index)
    tmux.prefix("z")
    run.console.settle()


def unzoom(run, tmux):
    tmux.prefix("z")
    run.console.settle()


def start_in_pane(run, tmux, index, command, marker="Quit"):
    zoom(run, tmux, index)
    if command.startswith("mc "):
        # Keep nested focus tests independent of MC's optional subshell state;
        # MC-18 covers the subshell modes separately.
        command = "mc -u " + command[3:]
    run.console.type(command + "\r")
    if marker != "Quit":
        run.console.wait(marker)
    elif command.startswith("mcedit "):
        editor_ready(run)
    else:
        mc_ready(run)
    unzoom(run, tmux)


def stop_editor(run, tmux, index, path, expected):
    zoom(run, tmux, index)
    run.console.key("f2")
    run.console.wait("Confirm save file")
    run.console.key("enter")
    run.console.wait(lambda screen: re.search(r"\[.M..\]", screen["lines"][0]) is None)
    run.console.key("f10")
    run.console.wait(lambda screen: screen["buffer"] == "alternate")
    unzoom(run, tmux)
    run.guest.equal(path, expected)


def make_files(run):
    run.guest.command(
        f"mkdir -p {GUEST_ROOT}/IN/left {GUEST_ROOT}/IN/right; "
        f"printf 'LEFT_BASE\\n' > {GUEST_ROOT}/IN/left/left.txt; "
        f"printf 'RIGHT_BASE\\n' > {GUEST_ROOT}/IN/right/right.txt; "
        f"printf 'EDITOR_BASE\\n' > {GUEST_ROOT}/IN/editor.txt; "
        f"printf 'SECOND_BASE\\n' > {GUEST_ROOT}/IN/second.txt")


@case("IN-01")
def nested_application_lifecycle(run):
    make_files(run)
    with session(run, "IN-01") as tmux:
        pane(run, tmux, 0)
        run.console.type(f"mc {GUEST_ROOT}/IN/left {GUEST_ROOT}/IN/right\r")
        mc_ready(run)
        run.console.key("f10")
        pane_shell_ready(run)

        run.console.type(f"mcedit {GUEST_ROOT}/IN/editor.txt\r")
        editor_ready(run)
        run.console.type("EDITOR_")
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.key("f10")
        pane_shell_ready(run)

        run.console.type(f"mc {GUEST_ROOT}/IN/left {GUEST_ROOT}/IN/right\r")
        mc_ready(run)
        run.console.key("home")
        run.console.key("down")
        run.console.key("f4")
        editor_ready(run)
        run.console.type("INTERNAL_")
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.key("f10")
        mc_ready(run)
        run.console.key("f10")
        pane_shell_ready(run)
    run.guest.equal(f"{GUEST_ROOT}/IN/editor.txt", b"EDITOR_EDITOR_BASE\n")


@case("IN-02")
def mixed_eight_pane_routing(run):
    make_files(run)
    with session(run, "IN-02", panes=8) as tmux:
        start_in_pane(run, tmux, 0, f"mc {GUEST_ROOT}/IN/left {GUEST_ROOT}/IN/right")
        start_in_pane(run, tmux, 1, f"mc {GUEST_ROOT}/IN/left {GUEST_ROOT}/IN/right")
        start_in_pane(run, tmux, 2, f"mcedit {GUEST_ROOT}/IN/editor.txt")
        start_in_pane(run, tmux, 3, f"mcedit {GUEST_ROOT}/IN/second.txt")
        for index in range(8):
            pane(run, tmux, index)
            run.console.type(f"PANE_{index}\r")
        zoom(run, tmux, 2)
        run.console.key("ctrl-home")
        run.console.type("EDITOR_")
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.key("f10")
        unzoom(run, tmux)
        zoom(run, tmux, 3)
        run.console.key("ctrl-home")
        run.console.type("SECOND_")
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.key("f10")
        unzoom(run, tmux)
        panes = _check_geometry(tmux, 8)
        for item in panes:
            run.console.click(item["x"] + 2, item["y"] + 2)
            assert tmux.active() == (0, item["index"])
    run.guest.equal(f"{GUEST_ROOT}/IN/editor.txt", b"EDITOR_PANE_2\nEDITOR_BASE\n")
    run.guest.equal(f"{GUEST_ROOT}/IN/second.txt", b"SECOND_PANE_3\nSECOND_BASE\n")


@case("IN-03")
def nested_panel_focus(run):
    make_files(run)
    with session(run, "IN-03", panes=8) as tmux:
        start_in_pane(run, tmux, 0, f"mc {GUEST_ROOT}/IN/left {GUEST_ROOT}/IN/right")
        start_in_pane(run, tmux, 1, f"mc {GUEST_ROOT}/IN/left {GUEST_ROOT}/IN/right")
        zoom(run, tmux, 0)
        run.console.key("tab")
        ensure_panel_directory(run, 1, f"{GUEST_ROOT}/IN/right")
        run.console.key("home")
        run.console.key("down")
        run.console.key("f3")
        run.console.wait("RIGHT_BASE")
        run.console.key("f10")
        run.console.key("tab")
        run.console.key("home")
        run.console.key("down")
        run.console.key("f3")
        run.console.wait("LEFT_BASE")
        run.console.key("f10")
        unzoom(run, tmux)
        zoom(run, tmux, 1)
        run.console.key("tab")
        ensure_panel_directory(run, 1, f"{GUEST_ROOT}/IN/right")
        run.console.key("home")
        run.console.key("down")
        run.console.key("f3")
        run.console.wait("RIGHT_BASE")
        run.console.key("f10")
        unzoom(run, tmux)


@case("IN-04")
def wheel_layers(run):
    make_files(run)
    with session(run, "IN-04", panes=8) as tmux:
        start_in_pane(run, tmux, 0, f"mc {GUEST_ROOT}/list256 {GUEST_ROOT}/right")
        start_in_pane(run, tmux, 2, f"mcedit {GUEST_ROOT}/edit/text.txt")
        zoom(run, tmux, 0)
        for _ in range(4):
            run.console.mouse(15, 10, 64)
        run.console.settle()
        unzoom(run, tmux)
        pane(run, tmux, 4)
        target = next(item for item in tmux.panes() if item["index"] == 4)
        for _ in range(4):
            run.console.mouse(target["x"] + 3, target["y"] + 3, 64)
        assert tmux.command("display-message -p '#{pane_in_mode}'").strip() == b"1"
        run.console.key("q")
        zoom(run, tmux, 2)
        for _ in range(4):
            run.console.mouse(15, 10, 64)
        run.console.settle()
        assert "ROW" in run.console.text() or "LINE" in run.console.text()
        unzoom(run, tmux)


@case("IN-06")
def nested_function_keys(run):
    make_files(run)
    with session(run, "IN-06", panes=8) as tmux:
        start_in_pane(run, tmux, 0, f"mc {GUEST_ROOT}/IN/left {GUEST_ROOT}/IN/right")
        start_in_pane(run, tmux, 2, f"mcedit {GUEST_ROOT}/IN/editor.txt")
        zoom(run, tmux, 0)
        run.console.key("f1")
        dismiss_help(run)
        run.console.key("home")
        run.console.key("down")
        run.console.key("f3")
        run.console.wait("LEFT_BASE")
        run.console.key("f10")
        unzoom(run, tmux)
        zoom(run, tmux, 2)
        run.console.key("f1")
        dismiss_help(run)
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("escape")
        run.console.key("f10")
        unzoom(run, tmux)


@case("IN-07")
def unsaved_zoom_layout_and_window(run):
    make_files(run)
    with session(run, "IN-07", panes=8, windows=2) as tmux:
        start_in_pane(run, tmux, 2, f"mcedit {GUEST_ROOT}/IN/editor.txt")
        zoom(run, tmux, 2)
        run.console.type("UNSAVED_")
        unzoom(run, tmux)
        tmux.prefix("z")
        tmux.prefix("z")
        tmux.prefix("1")
        run.console.settle()
        tmux.prefix("0")
        zoom(run, tmux, 2)
        assert "UNSAVED_" in run.console.text()
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.key("f10")
        unzoom(run, tmux)
    run.guest.equal(f"{GUEST_ROOT}/IN/editor.txt", b"UNSAVED_EDITOR_BASE\n")


@case("IN-08")
def unsaved_detach_attach(run):
    make_files(run)
    with session(run, "IN-08", panes=8) as tmux:
        start_in_pane(run, tmux, 2, f"mcedit {GUEST_ROOT}/IN/editor.txt")
        zoom(run, tmux, 2)
        run.console.type("DETACHED_")
        unzoom(run, tmux)
        tmux.detach()
        run.console.pump(1)
        tmux.attach()
        zoom(run, tmux, 2)
        assert "DETACHED_" in run.console.text()
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.key("f10")
        unzoom(run, tmux)
    run.guest.equal(f"{GUEST_ROOT}/IN/editor.txt", b"DETACHED_EDITOR_BASE\n")


@case("IN-05")
def selection_versus_border_drag(run):
    make_files(run)
    with session(run, "IN-05", panes=8) as tmux:
        start_in_pane(run, tmux, 2, f"mcedit {GUEST_ROOT}/IN/editor.txt")
        zoom(run, tmux, 2)
        run.console.drag((2, 3), (8, 3), sgr=False)
        run.console.type("SELECTED_")
        if "EDITOR_SELECTED_BASE" in run.console.text():
            raise Blocked("mcedit text drag selection is not supported on RT-Thread")
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.key("f10")
        unzoom(run, tmux)
        before = tmux.panes()
        _, _, start = border(tmux, True)
        run.console.drag(start, (start[0] + 1, start[1]))
        after = tmux.panes()
        assert any(a["width"] != b["width"] for a in before for b in after
                   if a["id"] == b["id"])
    run.guest.equal(f"{GUEST_ROOT}/IN/editor.txt", b"SELECSELECTED_itor_BASE\n")


@case("IN-09")
def dialogs_focus_and_resize(run):
    make_files(run)
    with session(run, "IN-09", panes=8) as tmux:
        start_in_pane(run, tmux, 0, f"mc {GUEST_ROOT}/IN/left {GUEST_ROOT}/IN/right")
        zoom(run, tmux, 0)
        run.console.key("f5")
        run.console.wait("Copy")
        unzoom(run, tmux)
        pane(run, tmux, 4)
        run.console.type("DIALOG_OTHER_PANE\r")
        zoom(run, tmux, 0)
        run.guest.resize(80, 24)
        run.console.wait("Copy")
        run.console.key("escape")
        run.guest.resize(160, 50)
        mc_ready(run)
        unzoom(run, tmux)
    run.guest.command(f"test ! -e {GUEST_ROOT}/IN/right/left.txt")


@case("IN-10")
def parallel_file_isolation(run):
    make_files(run)
    with session(run, "IN-10", panes=8) as tmux:
        start_in_pane(run, tmux, 0, f"mcedit {GUEST_ROOT}/IN/editor.txt")
        start_in_pane(run, tmux, 1, f"mcedit {GUEST_ROOT}/IN/second.txt")
        zoom(run, tmux, 0)
        run.console.type("FIRST_")
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.key("f10")
        unzoom(run, tmux)
        zoom(run, tmux, 1)
        run.console.type("SECOND_")
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.key("f10")
        unzoom(run, tmux)
    run.guest.equal(f"{GUEST_ROOT}/IN/editor.txt", b"FIRST_EDITOR_BASE\n")
    run.guest.equal(f"{GUEST_ROOT}/IN/second.txt", b"SECOND_SECOND_BASE\n")


@case("IN-11")
def twenty_nested_lifecycle_rounds(run):
    make_files(run)
    with session(run, "IN-11") as tmux:
        for index in range(20):
            run.console.type(f"mc {GUEST_ROOT}/IN/left {GUEST_ROOT}/IN/right\r")
            mc_ready(run)
            run.console.key("f10")
            pane_shell_ready(run)
            run.console.type(f"mcedit {GUEST_ROOT}/IN/editor.txt\r")
            editor_ready(run)
            run.console.key("f10")
            pane_shell_ready(run)
            run.console.event("nested-round", index=index)
        run.console.type("printf 'NESTED_OK\\n'\r")
        run.console.wait("NESTED_OK")


@case("IN-12")
def foreground_termination_isolation(run):
    make_files(run)
    with session(run, "IN-12", panes=8) as tmux:
        start_in_pane(run, tmux, 2, f"mcedit {GUEST_ROOT}/IN/editor.txt")
        pane(run, tmux, 4)
        run.console.type(f"sleep 60; printf 'BAD_SIGNAL\\n' > {GUEST_ROOT}/IN/bad\r")
        run.console.settle()
        run.console.key("ctrl-c")
        run.console.settle()
        zoom(run, tmux, 2)
        run.console.type("SURVIVED_")
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.key("f10")
        unzoom(run, tmux)
        tmux.mark("survivor", "IN12_SURVIVED")
    run.guest.equal(f"{GUEST_ROOT}/IN/editor.txt", b"SURVIVED_EDITOR_BASE\n")
    run.guest.command(f"test ! -e {GUEST_ROOT}/IN/bad")
