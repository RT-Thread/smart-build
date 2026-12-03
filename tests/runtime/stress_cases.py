"""Seeded repeatability, duration and bounded-resource scenarios."""

import os
import random
import time

from .cases import case
from .core import GUEST_ROOT
from .tmux_cases import _check_geometry, border, session


def selected_pane(run, tmux, index):
    tmux.prefix("q")
    run.console.key(str(index))
    run.console.settle()
    assert tmux.active() == (0, index)


@case("ST-01")
def hundred_focus_switches(run):
    with session(run, "ST-01", panes=8, windows=2) as tmux:
        for index in range(100):
            pane = index % 8
            selected_pane(run, tmux, pane)
            run.console.type(f"printf 'FOCUS_{index}\\n' >> {GUEST_ROOT}/focus\r")
            run.console.wait(f"FOCUS_{index}")
            if index % 8 == 0:
                tmux.prefix("1")
                tmux.prefix("0")
        data = run.guest.read(f"{GUEST_ROOT}/focus").decode()
        assert sum(line.startswith("FOCUS_") for line in data.splitlines()) == 100


@case("ST-02")
def fifty_lifecycle_rounds(run):
    with session(run, "ST-02") as tmux:
        for index in range(50):
            name = f"R{index}"
            tmux.command(f"new-window -d -t test -n {name} 'sleep 1'")
            tmux.command(f"kill-window -t test:{name}")
            run.console.event("lifecycle-round", index=index)
        tmux.mark("lifecycle", "LIFECYCLE_50_OK")
    run.guest.equal(f"{GUEST_ROOT}/ST-02/lifecycle", b"LIFECYCLE_50_OK\n")


@case("ST-03")
def ten_minute_interactive_output(run):
    seconds = int(os.environ.get("SBUILD_STRESS_OUTPUT_SECONDS", "600"))
    with session(run, "ST-03", panes=8) as tmux:
        for index in (6, 7):
            selected_pane(run, tmux, index)
            run.console.type(f"i=0; while :; do echo STREAM_{index}_$i; i=$((i+1)); sleep 1; done\r")
        deadline = time.monotonic() + seconds
        count = 0
        while time.monotonic() < deadline:
            selected_pane(run, tmux, count % 6)
            token = f"INTERACTIVE_{count}"
            run.console.type(f"printf '{token}\\n' >> {GUEST_ROOT}/stream\r")
            run.console.wait(token)
            count += 1
            run.console.event("interactive-round", count=count, seconds=seconds)
        assert count > 0
        for index in (6, 7):
            assert f"STREAM_{index}_".encode() in tmux.command(f"capture-pane -p -t test:W0.{index}")


@case("ST-04")
def resize_and_border_stress(run):
    with session(run, "ST-04", panes=8) as tmux:
        for index in range(20):
            cols, rows = ((80, 24), (120, 40), (160, 50))[index % 3]
            run.guest.resize(cols, rows)
            assert tmux.command("list-clients -F '#{client_width} #{client_height}'").strip() == \
                f"{cols} {rows}".encode()
            _check_geometry(tmux, 8)
        run.guest.resize(160, 50)
        for index in range(50):
            vertical = index % 2 == 0
            _, _, start = border(tmux, vertical)
            end = (start[0] + (1 if index % 4 < 2 else -1), start[1]) if vertical else \
                (start[0], start[1] + (1 if index % 4 < 2 else -1))
            run.console.drag(start, end)
            _check_geometry(tmux, 8)


@case("ST-05")
def seeded_long_run(run):
    seconds = int(os.environ.get("SBUILD_STRESS_SEEDED_SECONDS", "1800"))
    rng = random.Random(0x53425549)
    with session(run, "ST-05", panes=8, windows=2) as tmux:
        deadline = time.monotonic() + seconds
        actions = 0
        while time.monotonic() < deadline:
            action = rng.randrange(4)
            if action == 0:
                selected_pane(run, tmux, rng.randrange(8))
            elif action == 1:
                tmux.prefix("o")
            elif action == 2:
                tmux.prefix("n")
                tmux.prefix("0")
            else:
                selected_pane(run, tmux, rng.randrange(6))
                run.console.type(f"printf 'SEEDED_{actions}\\n' >> {GUEST_ROOT}/seeded\r")
                run.console.wait(f"SEEDED_{actions}")
            actions += 1
            run.console.event("seeded-action", index=actions, action=action)
        assert actions > 0
        run.guest.command(f"test -s {GUEST_ROOT}/seeded")


@case("ST-06")
def rates_and_bounded_failures(run):
    with session(run, "ST-06", panes=8) as tmux:
        for interval in (0.02, 0.008):
            run.console.interval = interval
            selected_pane(run, tmux, 0)
            for index in range(20):
                token = f"RATE_{int(interval * 1000)}_{index}"
                run.console.type(f"printf '{token}\\n' >> {GUEST_ROOT}/rates\r")
                run.console.wait(token)
        run.console.interval = 0.008
        failures = 0
        for index in range(1, 64):
            tmux.command(f"new-window -d -t test -n LIMIT{index}", check=False, timeout=10)
            if run.guest.last_status:
                failures = index
                break
        assert failures
        tmux.command("kill-window -t test:LIMIT1", check=False)
        tmux.command("new-window -d -t test -n RATE_RECOVERED")
        tmux.prefix("0")
        tmux.mark("rates-recovered", "RATE_RECOVERED")
    run.guest.equal(f"{GUEST_ROOT}/ST-06/rates-recovered", b"RATE_RECOVERED\n")
