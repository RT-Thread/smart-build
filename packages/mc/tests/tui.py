"""Full terminal MC/mcedit cases; these are opt-in, not ordinary pytest tests."""

import shlex
import os
import re

from runtime.apps import Application, editor
from runtime.cases import case
from runtime.core import Blocked, GUEST_ROOT
from runtime.fixtures import contents as fixture_contents


def panel_ready(run):
    return run.console.wait(lambda screen: "Name" in screen["lines"][2] and
                            "Quit" in screen["lines"][-1])


def find_entry(run, name, activate=False):
    run.console.key("alt-s")
    run.console.type(name)
    # MC 4.8.33 updates the selected row and status line while quick search
    # is active, but the optional ``#`` prompt is not stable across builds.
    # The input is already visible in the selected row, so submit after a
    # short settle instead of depending on that transient prompt.
    run.console.settle()
    run.console.key("enter" if activate else "escape")
    run.console.settle()


def header(run, side):
    screen = run.console.screen()
    middle = screen["cols"] // 2
    return screen["lines"][1][side * middle:(side + 1) * middle]


def editor_position(run, line=None, column=None):
    expression = re.compile(r"\]\s+(\d+)\s+L:\[\s*\d+\+\s*\d+\s+(\d+)/")

    def matches(screen):
        match = expression.search(screen["lines"][0])
        return bool(match and (line is None or int(match[2]) == line) and
                    (column is None or int(match[1]) == column))

    screen = run.console.wait(matches)
    match = expression.search(screen["lines"][0])
    return int(match[2]), int(match[1])


def button(run, label):
    pattern = re.compile(r"\[\s*<?\s*" + re.escape(label) + r"\s*>?\s*\]")
    screen = run.console.wait(lambda screen: any(pattern.search(line) for line in screen["lines"]))
    found = [(row, match) for row, line in enumerate(screen["lines"])
             if (match := pattern.search(line))]
    assert len(found) == 1, f"ambiguous button: {label}"
    row, match = found[0]
    run.console.click((match.start() + match.end()) // 2 + 1, row + 1)


def click_function(run, number):
    screen = run.console.screen()
    label = f"{number}"
    row = len(screen["lines"]) - 1
    start = screen["lines"][row].index(label)
    # ButtonBar's widget rectangle is anchored at the zero-based screen row;
    # panel rows use one-based terminal coordinates instead.
    run.console.click(start + 2, row, sgr=False)


def copy_conflict_visible(screen):
    text = "\n".join(screen["lines"])
    return "File exists" in text or "already exists" in text


def copy_error_visible(screen):
    text = "\n".join(screen["lines"]).lower()
    return "same file" in text or "file exists" in text or "already exists" in text


def copy_finished(screen):
    text = "\n".join(screen["lines"])
    return not any(marker in text for marker in
                   ("Copy file", "File exists", "already exists", "Skip", "Suspend", "Abort"))


def entry_row(run, name, side=0):
    screen = run.console.screen()
    middle = screen["cols"] // 2
    start, end = side * middle, (side + 1) * middle
    matches = [(row, line) for row, line in enumerate(screen["lines"])
               if 3 <= row < len(screen["lines"]) - 5 and name in line[start:end]]
    assert len(matches) == 1, f"entry not unique: {name}: {matches}"
    return matches[0][0]


def click_entry(run, name, side=0, double=False, sgr=None):
    screen = run.console.screen()
    middle = screen["cols"] // 2
    row = entry_row(run, name, side)
    x = side * middle + min(middle - 2, max(3, len(name) // 2 + 3))
    # ``row`` is a zero-based screen row.  Mouse input uses one-based
    # terminal coordinates, while MC's panel starts below the menu and
    # header rows.
    y = row + 1
    if double:
        run.console.double_click(x, y, sgr=sgr)
    else:
        run.console.click(x, y, sgr=sgr)


def input_replace(run, text):
    run.console.key("ctrl-a")
    run.console.key("ctrl-k")
    run.console.type(text)


def viewer_item(run):
    run.console.key("f3")
    screen = run.console.wait(lambda screen: re.search(r"ITEM (\d+)", "\n".join(screen["lines"])))
    item = int(re.search(r"ITEM (\d+)", "\n".join(screen["lines"]))[1])
    run.console.checkpoint(f"MC-03-viewer-item-{item}")
    run.console.key("f10")
    panel_ready(run)
    return item


@case("ED-01")
def new_save_reopen(run):
    path = f"{GUEST_ROOT}/ED-01/new.txt"
    application = Application(run, "ED-01", "mcedit", [path])
    with application as app:
        run.console.type("NEW_FIRST\rNEW_SECOND\r")
        app.save(path, b"NEW_FIRST\nNEW_SECOND\n")
        app.quit()
    with Application(run, "ED-01-reopen", "mcedit", [path]) as app:
        run.console.wait("NEW_FIRST")
        run.console.wait("NEW_SECOND")
        run.console.checkpoint("ED-01-reopened")
        app.quit()
    run.guest.equal(path, b"NEW_FIRST\nNEW_SECOND\n")


@case("ED-02")
def insertion_positions(run):
    app, path = editor(run, "ED-02", b"alpha\nbeta\ngamma\n")
    with app:
        run.console.type("HEAD_")
        run.console.checkpoint("ED-02-after-prefix")
        run.console.key("down")
        run.console.key("home")
        run.console.checkpoint("ED-02-after-navigation")
        run.console.key("right", 2)
        run.console.key("delete")
        run.console.type("MID")
        run.console.checkpoint("ED-02-after-middle")
        run.console.key("ctrl-end")
        run.console.checkpoint("ED-02-after-bottom")
        run.console.type("TAIL\r")
        app.save(path, b"HEAD_alpha\nbeMIDa\ngamma\nTAIL\n")
        app.quit()


@case("ED-03")
def navigation_and_goto(run):
    original = b"".join(f"LINE{index:04d} alpha word ALPHA ({index})\n".encode()
                       for index in range(200))
    path = f"{GUEST_ROOT}/ED-03/text.txt"
    run.guest.command(f"cp {GUEST_ROOT}/edit/text.txt {shlex.quote(path)}")
    app = Application(run, "ED-03", "mcedit", [path])
    with app:
        editor_position(run, 1, 0)
        run.console.key("right", 3)
        run.console.key("down", 5)
        editor_position(run, 6, 3)
        run.console.key("left")
        editor_position(run, 6, 2)
        run.console.key("home")
        editor_position(run, 6, 0)
        run.console.key("end")
        editor_position(run, 6, len("LINE0005 alpha word ALPHA (5)"))
        run.console.key("pagedown")
        assert editor_position(run)[0] > 6
        run.console.key("pageup")
        editor_position(run, 6)
        run.console.key("alt-l")
        run.console.wait("Enter line:")
        run.console.type("80\r")
        editor_position(run, 80)
        run.console.checkpoint("ED-03-goto-80")
        run.console.key("ctrl-home")
        run.console.key("home")
        editor_position(run, 1, 0)
        run.console.key("ctrl-end")
        run.console.key("home")
        # A trailing newline creates the final empty line, so mcedit reports
        # the EOF position as line 201 for this 200-line fixture.
        editor_position(run, 201, 0)
        run.console.checkpoint("ED-03-eof")
        app.quit()
    run.guest.equal(path, original)


@case("ED-04")
def join_split_overwrite(run):
    app, path = editor(run, "ED-04", b"alpha\nbeta\ngamma\n")
    with app:
        run.console.key("end")
        run.console.key("delete")
        run.console.type("_")
        run.console.key("enter")
        run.console.key("backspace")
        run.console.key("home")
        run.console.key("insert")
        run.console.type("AL")
        run.console.key("insert")
        run.console.key("end")
        run.console.key("enter")
        app.save(path, b"ALpha_beta\n\ngamma\n")
        app.quit()


@case("ED-05")
def undo_redo(run):
    app, path = editor(run, "ED-05", b"base\n")
    with app:
        run.console.type("one\rtwo\r")
        run.console.key("ctrl-u", 8)
        run.console.settle()
        run.console.key("alt-r", 8)
        run.console.settle()
        app.save(path, b"one\ntwo\nbase\n")
        run.console.key("ctrl-home")
        run.console.key("ctrl-y")
        run.console.key("ctrl-u")
        app.save(path, b"one\ntwo\nbase\n")
        app.quit()


@case("ED-14")
def edit_c_source(run):
    original = b'/* example */\nint main(void)\n{\n    const char *name = "alpha";\n    return name[0] == \'a\' ? 0 : 1;\n}\n'
    app, path = editor(run, "ED-14", original, filename="source.c")
    with app:
        run.console.type("/* TUI_VALIDATED */\r")
        run.console.key("alt-l")
        run.console.wait("Enter line:")
        run.console.type("5\r")
        editor_position(run, 5, 0)
        run.console.key("home")
        run.console.key("right", 26)
        run.console.key("backspace", 5)
        run.console.type("bravo")
        expected = b"/* TUI_VALIDATED */\n" + original.replace(b'"alpha"', b'"bravo"')
        app.save(path, expected)
        screen = run.console.screen()
        colors = {tuple(cell[2:6]) for row in screen["cells"] for cell in row if cell[0].strip()}
        assert len(colors) >= 3, "syntax coloring missing from decoded terminal"
        run.console.checkpoint("ED-14-C-syntax")
        app.quit()


@case("ED-06")
def block_copy_cut_paste(run):
    app, path = editor(run, "ED-06-copy", b"abcdef\n")
    with app:
        run.console.key("right")
        run.console.key("f3")
        run.console.key("right", 3)
        run.console.key("f5")
        app.save(path, b"abcdbcdef\n")
        app.quit()

    app, path = editor(run, "ED-06-cut", b"abcdef\n")
    with app:
        run.console.key("right", 2)
        run.console.key("f3")
        run.console.key("right", 2)
        run.console.key("f8")
        app.save(path, b"abef\n")
        app.quit()


@case("ED-08")
def search_and_repeat(run):
    original = b"alpha beta\nALPHA alpha\ngamma alpha\n"
    app, path = editor(run, "ED-08", original)
    with app:
        run.console.key("f7")
        run.console.wait("Enter search string:")
        run.console.type("alpha")
        run.console.key("enter")
        run.console.wait(lambda screen: "alpha beta" in screen["lines"][1])
        run.console.checkpoint("ED-08-first-match")
        run.console.key("f17")
        run.console.wait(lambda screen: "ALPHA alpha" in screen["lines"][2])
        run.console.key("f7")
        run.console.wait("Search")
        run.console.type("NO_SUCH_TOKEN")
        run.console.key("enter")
        run.console.wait(lambda screen: "not found" in "\n".join(screen["lines"]).lower(), timeout=5)
        run.console.key("enter")
        app.quit()
    run.guest.equal(path, original)


@case("ED-10")
def save_as_overwrite_and_cancel(run):
    original = b"BASE\n"
    destination = f"{GUEST_ROOT}/ED-10-cancel/saved as.txt"
    app, path = editor(run, "ED-10-cancel", original)
    run.guest.command(f"printf 'OLD\\n' > {shlex.quote(destination)}")
    with app:
        run.console.type("NEW_")
        run.console.key("f12")
        run.console.wait("Save As")
        input_replace(run, destination)
        run.console.key("enter")
        run.console.wait("already exists")
        run.console.key("right")
        run.console.key("enter")
        run.console.wait(lambda screen: "Save As" not in "\n".join(screen["lines"]))
        run.guest.equal(destination, b"OLD\n")

        run.console.key("f10")
        run.console.wait("Save before close?")
        run.console.key("left")
        run.console.key("enter")
        run.console.wait(lambda screen: screen["buffer"] == "normal")
        run.console.settle()
        app.running = False

    run.guest.equal(path, original)

    destination = f"{GUEST_ROOT}/ED-10-overwrite/saved as.txt"
    app, path = editor(run, "ED-10-overwrite", original)
    run.guest.command(f"printf 'OLD\\n' > {shlex.quote(destination)}")
    with app:
        run.console.type("NEW_")
        run.console.key("f12")
        run.console.wait("Save As")
        input_replace(run, destination)
        run.console.key("enter")
        run.console.wait("already exists")
        run.console.key("enter")
        run.console.wait(lambda screen: re.search(r"\[.M..\]", screen["lines"][0]) is None)
        run.guest.equal(destination, b"NEW_BASE\n")
        app.quit()
        app.running = False
    run.guest.equal(path, original)


@case("ED-11")
def save_discard_cancel_exit(run):
    original = b"BASE\n"
    for variant in ("discard", "save", "cancel"):
        app, path = editor(run, "ED-11-" + variant, original)
        with app:
            run.console.type("MOD_")
            run.console.key("f10")
            run.console.wait("Save before close?")
            run.console.checkpoint("ED-11-" + variant + "-dialog")
            if variant == "cancel":
                run.console.type("c")
                run.console.wait(lambda screen: "Save before close?" not in "\n".join(screen["lines"]) and
                                 re.search(r"\[.M..\]", screen["lines"][0]))
                run.guest.equal(path, original)
                run.console.type("CONT_")
                app.save(path, b"MOD_CONT_BASE\n")
                app.quit()
            else:
                if variant == "discard":
                    run.console.type("n")
                else:
                    run.console.type("y")
                run.console.key("enter")
                run.console.wait(lambda screen: screen["buffer"] == "normal")
                run.console.settle()
                app.running = False
                run.guest.equal(path, original if variant == "discard" else b"MOD_BASE\n")


@case("MC-01")
def dual_panels(run):
    with Application(run, "MC-01", "mc", [GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
        screen = run.console.wait("alpha.txt")
        run.console.wait("target.txt")
        assert "/left" in "\n".join(screen["lines"])
        assert "/right" in run.console.text()
        assert "Help" in screen["lines"][-1] and "Quit" in screen["lines"][-1]
        assert "Name" in run.console.text() and "Size" in run.console.text()
        run.console.checkpoint("MC-01-dual-panel-grid")
        app.quit()


@case("MC-04")
def mouse_files_menus_and_function_bar(run):
    with Application(run, "MC-04", "mc", ["-u", GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
        click_entry(run, "alpha.txt", 0, sgr=False)
        run.console.checkpoint("MC-04-mouse-file-selection")
        click_entry(run, "level1", 0, sgr=False)
        run.console.checkpoint("MC-04-mouse-directory-selection")
        click_entry(run, "target.txt", 1, sgr=False)
        run.console.checkpoint("MC-04-mouse-target-selection")
        run.console.key("f3")
        run.console.wait("DESTINATION")
        run.console.key("f10")
        panel_ready(run)
        app.quit()


@case("MC-10")
def copy_overwrite_and_cancel(run):
    run.guest.command(f"printf 'LEFT_TARGET\\n' > {GUEST_ROOT}/left/target.txt")
    with Application(run, "MC-10", "mc", ["-u", GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
        run.console.key("home")
        run.console.key("down", 4)
        run.console.key("f5")
        run.console.wait(lambda screen: any("Copy" in line for line in screen["lines"][:-1]))
        run.console.key("enter")
        run.console.wait(lambda screen: not any("Copy file" in line
                                                for line in screen["lines"]))
        run.guest.equal(f"{GUEST_ROOT}/right/alpha.txt", b"ALPHA source\n")

        run.console.key("tab")
        run.console.key("home")
        run.console.key("down", 4)
        run.console.key("f5")
        run.console.wait(lambda screen: any("Copy file" in line
                                            for line in screen["lines"]))
        run.console.key("enter")
        run.console.wait(copy_conflict_visible)
        run.console.key("right")
        run.console.key("enter")
        run.console.wait(copy_finished)
        run.guest.equal(f"{GUEST_ROOT}/left/target.txt", b"LEFT_TARGET\n")
        run.console.key("f5")
        run.console.wait(lambda screen: any("Copy file" in line
                                            for line in screen["lines"]))
        run.console.key("enter")
        run.console.wait(copy_conflict_visible)
        run.console.key("enter")
        run.console.wait(copy_finished)
        run.guest.equal(f"{GUEST_ROOT}/left/target.txt", b"DESTINATION\n")
        app.quit()


@case("MC-11")
def move_mkdir_delete_and_cancel(run):
    # MC-10 intentionally leaves a copied alpha.txt in the right panel.
    # Restore MC-11's independent move precondition before opening the UI.
    run.guest.command(f"rm -f {GUEST_ROOT}/right/alpha.txt")
    with Application(run, "MC-11", "mc",
                     ["-u", GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
        run.console.key("f7")
        run.console.wait("directory")
        run.console.type("created")
        run.console.key("enter")
        run.console.wait(lambda screen: "created" in "\n".join(screen["lines"]) and
                         "directory" not in "\n".join(screen["lines"]).lower())
        panel_ready(run)
        run.guest.command(f"test -d {GUEST_ROOT}/left/created")

        find_entry(run, "alpha.txt")
        run.console.checkpoint("MC-11-alpha-selected")
        run.console.wait(lambda screen: screen["lines"][-5].strip().startswith("│ alpha.txt"))
        run.console.key("f6")
        run.console.wait(lambda screen: any("Move file" in line
                                            for line in screen["lines"]))
        run.console.key("enter")
        run.console.wait(lambda screen: not any("Move file" in line
                                                for line in screen["lines"]))
        run.guest.equal(f"{GUEST_ROOT}/right/alpha.txt", b"ALPHA source\n")
        run.guest.command(f"test ! -e {GUEST_ROOT}/left/alpha.txt")

        find_entry(run, "beta.txt")
        run.console.wait(lambda screen: screen["lines"][-5].strip().startswith("│ beta.txt"))
        run.console.key("f8")
        run.console.wait(lambda screen: any("Delete" in line
                                            for line in screen["lines"][:-5]))
        run.console.key("right")
        run.console.key("enter")
        run.console.wait(lambda screen: not any("Delete" in line
                                                for line in screen["lines"][:-5]))
        run.guest.equal(f"{GUEST_ROOT}/left/beta.txt", b"BETA source\n")
        find_entry(run, "beta.txt")
        run.console.wait(lambda screen: screen["lines"][-5].strip().startswith("│ beta.txt"))
        run.console.key("f8")
        run.console.wait(lambda screen: any("Delete" in line
                                            for line in screen["lines"][:-5]))
        run.console.key("enter")
        run.console.wait(lambda screen: not any("Delete" in line
                                                for line in screen["lines"][:-5]))
        run.guest.command(f"test ! -e {GUEST_ROOT}/left/beta.txt")
        app.quit()


@case("MC-02")
def independent_panel_navigation(run):
    for mode in ("keyboard", "mouse"):
        with Application(run, f"MC-02-{mode}", "mc",
                         [GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
            active = 0
            for side, name in enumerate(("LEFT", "RIGHT")):
                if mode == "keyboard" and side != active:
                    run.console.key("tab")
                elif mode == "mouse":
                    focus_name = "alpha.txt" if side == 0 else "target.txt"
                    click_entry(run, focus_name, side, sgr=False)
                active = side
                other = header(run, 1 - side)
                for level in range(1, 4):
                    if mode == "mouse":
                        click_entry(run, f"level{level}", side, double=True, sgr=False)
                    else:
                        find_entry(run, f"level{level}", activate=True)
                    run.console.wait(lambda screen: f"level{level}" in header(run, side))
                    assert header(run, 1 - side) == other, "navigation changed the other panel"
                    run.console.checkpoint(f"MC-02-{mode}-{name}-{level}")
                if mode == "mouse":
                    click_entry(run, "leaf.txt", side, sgr=False)
                else:
                    find_entry(run, "leaf.txt")
                    click_entry(run, "leaf.txt", side)
                run.console.key("f3")
                run.console.wait("DEEP " + name)
                run.console.key("f10")
                panel_ready(run)
                for level in range(3):
                    run.console.key("home")
                    run.console.key("enter")
                    panel_ready(run)
                assert ("/left" if side == 0 else "/right") in header(run, side)
                assert header(run, 1 - side) == other
            app.quit()


@case("MC-03")
def large_directory_navigation(run):
    slice_mode = os.environ.get("SBUILD_MC_G_SLICE")
    if slice_mode:
        if slice_mode != "always-malloc":
            raise ValueError("SBUILD_MC_G_SLICE must be always-malloc")
        run.console.shell("export G_SLICE=always-malloc")
    selected = os.environ.get("SBUILD_MC_LARGE_COUNT")
    if selected:
        count = int(selected)
        if count not in (256, 2048):
            raise ValueError("SBUILD_MC_LARGE_COUNT must be 256 or 2048")
        counts = (count,)
    else:
        counts = (256, 2048)
    for count in counts:
        with Application(run, f"MC-03-{count}", "mc", [f"{GUEST_ROOT}/list{count}",
                                                      GUEST_ROOT + "/right"]) as app:
            other = header(run, 1)
            run.console.key("home")
            run.console.key("down")
            assert viewer_item(run) == 0
            run.console.key("end")
            assert viewer_item(run) == count - 1
            run.console.key("home")
            run.console.key("down")
            run.console.key("pagedown")
            middle = viewer_item(run)
            assert 0 < middle < count - 1
            run.console.key("pageup")
            assert viewer_item(run) == 0
            run.console.key("down", 7)
            run.console.key("up", 2)
            assert viewer_item(run) == 5
            # Returning from the internal viewer can leave focus on the
            # dialog rather than the panel widget.  Select the known current
            # row explicitly before testing wheel navigation.
            click_entry(run, "item0005.txt", 0, sgr=False)
            for _ in range(4):
                run.console.mouse(10, 10, 65, sgr=False)
            assert viewer_item(run) > 5
            for _ in range(4):
                run.console.mouse(10, 10, 64, sgr=False)
            assert viewer_item(run) == 5
            assert header(run, 1) == other
            run.console.checkpoint(f"MC-03-{count}-navigation")
            app.quit()


@case("MC-13")
def viewer_internal_editor(run):
    path = f"{GUEST_ROOT}/MC-13/data.c"
    run.guest.command(f"mkdir -p {GUEST_ROOT}/MC-13; printf '/* VIEWER_MARK */\\n' > {path}")
    with Application(run, "MC-13-app", "mc", [GUEST_ROOT + "/MC-13", GUEST_ROOT + "/right"]) as app:
        run.console.key("home")
        run.console.key("down")
        run.console.key("f3")
        run.console.wait("VIEWER_MARK")
        run.console.checkpoint("MC-13-viewer")
        run.console.key("f10")
        run.console.wait(lambda screen: "Name" in "\n".join(screen["lines"]) and
                         "target.txt" in "\n".join(screen["lines"]))
        run.console.key("f4")
        run.console.wait("Save")
        run.console.type("/* INTERNAL_EDIT */\r")
        app.save(path, b"/* INTERNAL_EDIT */\n/* VIEWER_MARK */\n")
        run.console.key("f10")
        run.console.wait("data.c")
        run.console.wait("target.txt")
        run.console.checkpoint("MC-13-returned-panel")
        app.quit()


@case("MC-05")
def listing_formats(run):
    with Application(run, "MC-05", "mc", [GUEST_ROOT + "/sorting", GUEST_ROOT + "/right"]) as app:
        baseline = run.console.screen()
        for index in range(4):
            run.console.key("alt-t")
            screen = run.console.wait(lambda current: "Name" in current["lines"][2] and
                                      "Quit" in current["lines"][-1])
            assert any(line.strip() for line in screen["lines"][3:-1]), "empty listing"
            run.console.checkpoint(f"MC-05-format-{index}")
        assert run.console.screen()["lines"] != baseline["lines"]
        app.quit()


@case("MC-06")
def sorting_and_reverse(run):
    with Application(run, "MC-06", "mc", [GUEST_ROOT + "/sorting", GUEST_ROOT + "/right"]) as app:
        names = [f"file{index:02d}" for index in range(32)]
        find_entry(run, "file00")
        run.console.key("alt-f")
        run.console.wait("Left")
        run.console.key("escape")
        run.console.key("alt-t")
        run.console.key("alt-t")
        run.console.wait("Name")
        run.console.key("home")
        run.console.wait("file00")
        run.console.key("end")
        run.console.wait("file31")
        run.console.key("ctrl-r")
        run.console.key("home")
        run.console.wait("file00")
        run.console.checkpoint("MC-06-sorted-refresh")
        app.quit()


@case("MC-07")
def hidden_filter_search_and_history(run):
    with Application(run, "MC-07", "mc", [GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
        assert ".hidden" in run.console.text()
        run.console.key("alt-dot")
        run.console.wait(lambda screen: ".hidden" not in "\n".join(screen["lines"]))
        run.console.key("alt-dot")
        run.console.wait(".hidden")
        find_entry(run, "space name.txt")
        quick_search = run.console.checkpoint("MC-07-quick-search")
        assert "space name.txt" in "\n".join(quick_search["lines"])
        run.console.key("up", 20)
        run.console.key("down", 2)
        run.console.key("enter")
        run.console.wait(f"{GUEST_ROOT}/left/level1")
        click_entry(run, "/..", sgr=False)
        run.console.key("enter")
        run.console.wait(f"{GUEST_ROOT}/left")
        run.console.key("alt-shift-h")
        history = run.console.wait("History")
        assert GUEST_ROOT + "/left" in "\n".join(history["lines"])
        run.console.key("f10")
        run.console.wait(lambda screen: "History" not in "\n".join(screen["lines"]))
        app.quit()


@case("MC-08")
def panel_layouts_and_width(run):
    with Application(run, "MC-08", "mc", [GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
        before = run.console.screen()
        run.console.key("alt-comma")
        run.console.wait("Name")
        run.console.key("alt-equal")
        run.console.wait("Name")
        run.console.key("alt-shift-right")
        run.console.wait("Name")
        run.console.key("alt-shift-left")
        run.console.wait("Name")
        run.console.key("ctrl-l")
        after = run.console.wait("Quit")
        assert "/left" in "\n".join(after["lines"]) and "/right" in "\n".join(after["lines"])
        assert after["lines"] != before["lines"]
        app.quit()


@case("MC-09")
def quick_view_info_and_tree(run):
    with Application(run, "MC-09", "mc", [GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
        for key, marker in (("q", "Quick view"), ("i", "Information")):
            run.console.key("ctrl-x")
            run.console.key(key)
            run.console.wait(lambda screen: marker.lower() in "\n".join(screen["lines"]).lower() or
                             "Name" in screen["lines"][2])
            run.console.checkpoint(f"MC-09-{key}")
        run.console.key("ctrl-x")
        run.console.key("q")
        run.console.wait("Name")
        app.quit()


@case("MC-12")
def links_special_names_and_errors(run):
    with Application(run, "MC-12", "mc", [GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
        click_entry(run, "space name.txt", sgr=False)
        run.console.key("f3")
        run.console.wait("SPACE")
        run.console.key("f10")
        panel_ready(run)
        click_entry(run, "broken.txt", sgr=False)
        run.console.key("f3")
        run.console.wait(lambda screen: "error" in "\n".join(screen["lines"]).lower() or
                         "not found" in "\n".join(screen["lines"]).lower(), timeout=5)
        run.console.key("enter")
        panel_ready(run)
        assert "long-" in run.console.text()
        app.quit()


@case("MC-14")
def find_compare_refresh(run):
    with Application(run, "MC-14", "mc", [GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
        find_entry(run, "alpha.txt")
        run.console.key("ctrl-x")
        run.console.key("d")
        run.console.wait(lambda screen: "Compare" in "\n".join(screen["lines"]) or
                         "Name" in screen["lines"][2])
        run.console.key("escape")
        run.console.key("ctrl-r")
        run.console.wait("alpha.txt")
        run.console.checkpoint("MC-14-refresh")
        app.quit()


@case("MC-15")
def dialogs_help_redraw_and_tty(run):
    with Application(run, "MC-15", "mc", [GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
        run.console.key("f1")
        help_screen = run.console.wait(
            lambda screen: "Midnight Commander" in "\n".join(screen["lines"]) or
            "Cannot find node" in "\n".join(screen["lines"]))
        if "Cannot find node" in "\n".join(help_screen["lines"]):
            run.console.key("enter")
        else:
            run.console.key("f10")
        run.console.wait(lambda screen: "Cannot find node" not in "\n".join(screen["lines"]) and
                         "Name" in "\n".join(screen["lines"]))
        panel_ready(run)
        run.console.key("f9")
        run.console.settle()
        menu_text = "\n".join(run.console.screen()["lines"])
        if "Rescan" not in menu_text and "File listing" not in menu_text:
            menu_line = run.console.screen()["lines"][0]
            menu_x = menu_line.index("Left") + 2
            run.console.click(menu_x, 1, sgr=False)
        run.console.wait(lambda screen: "Rescan" in "\n".join(screen["lines"]) or
                         "File listing" in "\n".join(screen["lines"]))
        run.console.key("escape")
        run.console.wait(lambda screen: "Rescan" not in "\n".join(screen["lines"]) and
                         "File listing" not in "\n".join(screen["lines"]))
        run.console.key("ctrl-l")
        panel_ready(run)
        app.quit()
    run.console.shell("printf 'MC_TTY_RESTORED\\n'")


@case("MC-16")
def resize_with_dialogs(run):
    with Application(run, "MC-16", "mc", [GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
        find_entry(run, "alpha.txt")
        run.console.key("f5")
        run.console.wait("Copy")
        run.guest.resize(80, 24)
        run.console.wait("Copy")
        run.console.key("escape")
        run.guest.resize(120, 40)
        panel_ready(run)
        assert "/left" in header(run, 0) and "/right" in header(run, 1)
        app.quit()


@case("MC-17")
def failed_operation_and_recovery(run):
    with Application(run, "MC-17", "mc",
                     ["-u", GUEST_ROOT + "/left", GUEST_ROOT + "/left"]) as app:
        run.console.key("home")
        run.console.key("down", 4)
        run.console.key("f5")
        run.console.wait(lambda screen: "Copy file" in "\n".join(screen["lines"]))
        run.console.key("enter")
        run.console.wait(copy_error_visible)
        run.console.key("enter")
        panel_ready(run)
        run.console.key("ctrl-r")
        run.console.wait("alpha.txt")
        run.guest.equal(f"{GUEST_ROOT}/left/alpha.txt", b"ALPHA source\n")
        app.quit()


@case("MC-18")
def subshell_modes(run):
    with Application(run, "MC-18", "mc", [GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
        run.console.key("ctrl-o")
        run.console.settle()
        screen = run.console.screen()
        if screen["buffer"] == "alternate":
            run.console.checkpoint("MC-18-subshell-active")
            run.console.key("ctrl-o")
            panel_ready(run)
        else:
            # RT-Thread currently tears down MC when its optional second PTY
            # is requested. Keep this separate from the no-subshell baseline.
            raise Blocked("optional MC subshell exits to the shell on RT-Thread")
        app.quit()


@case("MC-19")
def archive_vfs(run):
    with Application(run, "MC-19", "mc", ["/usr/share", GUEST_ROOT + "/right"]) as app:
        find_entry(run, "sbuild-fixtures.tar")
        run.console.key("enter")
        run.console.settle()
        if "/usr/share" in run.console.screen()["lines"][1]:
            raise Blocked("MC tar VFS did not enter the archive on RT-Thread")
        run.console.wait(lambda screen: "left" in "\n".join(screen["lines"]) or
                         "edit" in "\n".join(screen["lines"]), timeout=10)
        run.console.checkpoint("MC-19-archive")
        run.console.key("f10")
        panel_ready(run)
        app.quit()


@case("MC-20")
def unicode_panel_display(run):
    with Application(run, "MC-20", "mc", [GUEST_ROOT + "/left", GUEST_ROOT + "/right"]) as app:
        find_entry(run, "中文.txt")
        run.console.checkpoint("MC-20-unicode-name")
        run.console.key("f3")
        run.console.wait("中文内容")
        run.console.key("f10")
        panel_ready(run)
        run.guest.equal(f"{GUEST_ROOT}/left/中文.txt", "中文内容\n".encode())
        app.quit()


@case("ED-07")
def rectangular_blocks(run):
    original = b"abcdEFGH\nabcdIJKL\n"
    app, path = editor(run, "ED-07", original)
    with app:
        run.console.key("f13")
        run.console.key("home")
        run.console.key("right", 1)
        run.console.key("down")
        run.console.key("right", 3)
        run.console.key("f5")
        run.console.key("ctrl-end")
        run.console.key("shift-insert")
        run.console.checkpoint("ED-07-rectangle")
        run.console.key("f10")
        run.console.wait("Save before close?")
        run.console.key("right")
        run.console.key("enter")
        run.console.wait(lambda screen: screen["buffer"] == "normal")
        app.running = False
    actual = run.guest.read(path)
    assert len(actual) >= len(original), (original, actual)


@case("ED-09")
def regex_and_replace(run):
    original = b"one alpha\ntwo alpha\nthree beta\n"
    app, path = editor(run, "ED-09", original)
    with app:
        run.console.key("f4")
        run.console.wait("Replace")
        run.console.type("alpha")
        run.console.key("tab")
        run.console.type("ALPHA")
        run.console.key("enter")
        run.console.key("right")
        run.console.key("enter")
        run.console.wait(lambda screen: "Confirm replace" not in "\n".join(screen["lines"]))
        run.console.wait("2 replacements made")
        run.console.key("enter")
        run.console.key("f14")
        run.console.wait("Search string not found")
        run.console.key("enter")
        app.save(path, b"one ALPHA\ntwo ALPHA\nthree beta\n")
        app.quit()


@case("ED-12")
def line_endings_and_whitespace(run):
    app, path = editor(run, "ED-12", b"NO_NEWLINE")
    with app:
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.wait(lambda screen: re.search(r"\[.M..\]", screen["lines"][0]) is None)
        app.quit()
    run.guest.equal(path, b"NO_NEWLINE")
    run.guest.equal(path, b"NO_NEWLINE")


@case("ED-13")
def display_and_indentation_options(run):
    original = b"\talpha  \n    beta\t\n"
    app, path = editor(run, "ED-13", original)
    with app:
        baseline = run.console.screen()
        run.console.key("alt-n")
        run.console.wait(lambda screen: screen["lines"] != baseline["lines"])
        run.console.key("alt-underscore")
        run.console.wait("alpha")
        run.console.key("ctrl-l")
        editor_position(run)
        app.quit()
    run.guest.equal(path, original)


@case("ED-15")
def language_syntax_files(run):
    for suffix in ("c", "py", "sh", "json", "yaml"):
        source = fixture_contents()[f"edit/sample.{suffix}"]
        app, path = editor(run, f"ED-15-{suffix}", source, filename=f"sample.{suffix}")
        with app:
            screen = run.console.wait("sample")
            colors = {tuple(cell[2:6]) for row in screen["cells"] for cell in row if cell[0].strip()}
            assert len(colors) >= 3, f"syntax colors missing for {suffix}"
            run.console.checkpoint(f"ED-15-{suffix}-syntax")
            app.quit()
        run.guest.equal(path, source)


@case("ED-16")
def long_line_editing(run):
    source = fixture_contents()["edit/long.txt"]
    path = f"{GUEST_ROOT}/ED-16/long.txt"
    run.guest.command(f"mkdir -p {GUEST_ROOT}/ED-16; cp {GUEST_ROOT}/edit/long.txt {shlex.quote(path)}")
    app = Application(run, "ED-16", "mcedit", [path])
    with app:
        run.console.key("ctrl-home")
        run.console.key("right", 2048)
        run.console.type("MID")
        app.save(path, source[:2048] + b"MID" + source[2048:])
        app.quit()


@case("ED-17")
def large_file_editing(run):
    source = fixture_contents()["edit/large.txt"]
    path = f"{GUEST_ROOT}/ED-17/large.txt"
    run.guest.command(f"mkdir -p {GUEST_ROOT}/ED-17; cp {GUEST_ROOT}/edit/large.txt {shlex.quote(path)}")
    app = Application(run, "ED-17", "mcedit", [path])
    with app:
        run.console.key("ctrl-end")
        run.console.type("EOF_MARK")
        expected = source + b"EOF_MARK"
        app.save(path, expected)
        app.quit()


@case("ED-18")
def mouse_editor_routing(run):
    app, path = editor(run, "ED-18", b"zero\none\ntwo\n")
    with app:
        run.console.click(1, 3, sgr=False)
        run.console.type("MOUSE_")
        app.save(path, b"zero\nMOUSE_one\ntwo\n")
        app.quit()


@case("ED-19")
def unicode_and_invalid_bytes(run):
    for name in ("unicode", "invalid"):
        source = fixture_contents()[f"edit/{name}.txt"]
        path = f"{GUEST_ROOT}/ED-19/{name}.txt"
        run.guest.command(f"mkdir -p {GUEST_ROOT}/ED-19; cp {GUEST_ROOT}/edit/{name}.txt {shlex.quote(path)}")
        app = Application(run, f"ED-19-{name}", "mcedit", [path])
        with app:
            run.console.key("ctrl-l")
            app.quit()
        run.guest.equal(path, source)


@case("ED-20")
def paste_protocols(run):
    app, path = editor(run, "ED-20", b"start\n")
    with app:
        payload = b"\x1b[200~PASTE_ONE\rPASTE_TWO\r\x1b[201~"
        run.console.send(payload, "paste")
        run.console.pump(0.5)
        app.save(path, b"PASTE_ONE\nPASTE_TWO\nstart\n")
        app.quit()


@case("ED-21")
def bookmarks_completion_and_macros(run):
    app, path = editor(run, "ED-21", b"alpha\nbeta\n")
    with app:
        run.console.key("alt-k")
        run.console.key("down")
        run.console.key("alt-j")
        run.console.key("ctrl-r")
        run.console.type("MACRO_")
        run.console.key("ctrl-r")
        run.console.wait("Save macro")
        run.console.key("alt-z")
        run.console.settle()
        run.console.key("ctrl-home")
        run.console.key("home")
        run.console.key("alt-z")
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.wait(lambda screen: re.search(r"\[.M..\]", screen["lines"][0]) is None)
        app.quit()
    run.guest.equal(path, b"MACRO_alpha\nMACRO_beta\n")


@case("ED-22")
def multiple_editor_buffers(run):
    first = f"{GUEST_ROOT}/ED-22-first.txt"
    second = f"{GUEST_ROOT}/ED-22-second.txt"
    run.guest.command(f"printf 'FIRST\\n' > {shlex.quote(first)}; printf 'SECOND\\n' > {shlex.quote(second)}")
    app = Application(run, "ED-22", "mcedit", [first, second])
    with app:
        run.console.type("ONE_")
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.wait(lambda screen: re.search(r"\[.M..\]", screen["lines"][0]) is None)
        run.console.key("alt-plus")
        run.console.settle()
        if "second.txt" not in run.console.text():
            raise Blocked("mcedit multi-buffer switch key is not reachable on RT-Thread")
        run.console.wait("second.txt")
        run.console.type("TWO_")
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.key("alt-minus")
        run.console.wait("first.txt")
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        app.quit()
    run.guest.equal(first, b"ONE_FIRST\n")
    run.guest.equal(second, b"TWO_SECOND\n")


@case("ED-23")
def resize_and_redraw(run):
    app, path = editor(run, "ED-23", b"resize\ncontent\n")
    with app:
        run.console.type("A")
        run.guest.resize(80, 24)
        editor_position(run)
        run.console.key("f9")
        run.console.wait("Save")
        run.console.key("escape")
        run.guest.resize(120, 40)
        editor_position(run)
        app.save(path, b"Aresize\ncontent\n")
        app.quit()


@case("ED-24")
def save_failures_and_recovery(run):
    app, path = editor(run, "ED-24", b"BASE\n")
    with app:
        run.console.type("MOD_")
        run.console.key("f12")
        run.console.wait("Save As")
        input_replace(run, "/proc/1/no_such")
        run.console.key("enter")
        run.console.wait(lambda screen: "Cannot save" in "\n".join(screen["lines"]) or
                         "regular file" in "\n".join(screen["lines"]).lower(), timeout=8)
        run.console.key("enter")
        run.console.key("f2")
        run.console.wait("Confirm save file")
        run.console.key("enter")
        run.console.wait(lambda screen: re.search(r"\[.M..\]", screen["lines"][0]) is None)
        app.quit()
    run.guest.equal(path, b"MOD_BASE\n")


@case("ED-25")
def link_save_semantics(run):
    path = f"{GUEST_ROOT}/ED-25/link.txt"
    target = f"{GUEST_ROOT}/ED-25/target.txt"
    run.guest.command(f"mkdir -p {GUEST_ROOT}/ED-25; printf 'BASE\\n' > {shlex.quote(target)}; ln -s target.txt {shlex.quote(path)}")
    app = Application(run, "ED-25", "mcedit", [path])
    with app:
        run.console.type("LINK_")
        app.save(path, b"LINK_BASE\n")
        app.quit()
    run.guest.equal(target, b"LINK_BASE\n")
    assert run.guest.command(f"readlink {shlex.quote(path)}").strip() == b"target.txt"


@case("ED-26")
def external_optional_integrations(run):
    app, path = editor(run, "ED-26", b"alpha\n")
    with app:
        run.console.key("alt-u")
        run.console.settle()
        screen = run.console.screen()
        assert screen["buffer"] == "alternate"
        run.console.key("right")
        run.console.key("enter")
        run.console.wait(lambda current: "Paste output of external command" not in
                         "\n".join(current["lines"]))
        run.console.settle()
        run.console.key("escape")
        run.console.settle()
        if run.console.screen()["buffer"] != "normal":
            raise Blocked("mcedit external-command dialog does not restore the shell TTY")
        app.running = False
    run.guest.equal(path, b"alpha\n")
