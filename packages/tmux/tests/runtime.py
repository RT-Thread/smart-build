"""Serial-console runtime checks for the tmux package."""


def version_and_pty(shell):
    version = shell.command("tmux -V")
    if "tmux 3.3a" not in version:
        raise AssertionError(f"unexpected tmux version: {version[-300:]!r}")
    shell.command("test -d /dev/pts")
    shell.command("test -r /proc/mounts")


def default_socket_and_windows(shell):
    shell.command("tmux new-session -d -s sbuild-smoke 'sleep 60'")
    try:
        shell.command("tmux has-session -t sbuild-smoke")
        sessions = shell.command("tmux list-sessions")
        if "sbuild-smoke:" not in sessions:
            raise AssertionError(f"tmux session missing: {sessions[-300:]!r}")
        shell.command("tmux new-window -d -t sbuild-smoke 'sleep 60'")
        windows = shell.command("tmux list-windows -t sbuild-smoke")
        if "0:" not in windows or "1:" not in windows:
            raise AssertionError(f"tmux windows missing: {windows[-500:]!r}")
        shell.command("tmux select-window -t sbuild-smoke:0")
        windows = shell.command("tmux list-windows -t sbuild-smoke")
        if "0:" not in windows:
            raise AssertionError(f"tmux window 0 missing: {windows[-300:]!r}")
    finally:
        shell.command("tmux kill-session -t sbuild-smoke")


def pane_io_and_detach(shell):
    shell.command("rm -f /tmp/sbuild-pane.txt")
    shell.command("tmux new-session -d -s sbuild-pane")
    try:
        shell.command("tmux send-keys -t sbuild-pane:0.0 'echo PANE_READY > /tmp/sbuild-pane.txt' Enter")
        for _ in range(10):
            if "PANE_READY" in shell.command("cat /tmp/sbuild-pane.txt 2>/dev/null || true"):
                break
        else:
            raise AssertionError("tmux pane did not execute its shell command")
        shell.interactive("tmux attach-session -t sbuild-pane", "PANE_READY", ("\x02", "d"))
        shell.command("tmux has-session -t sbuild-pane")
    finally:
        if shell.at_prompt:
            shell.command("tmux kill-session -t sbuild-pane")
            shell.command("rm -f /tmp/sbuild-pane.txt")


CASES = (
    ("version-and-pty", version_and_pty),
    ("default-socket-and-windows", default_socket_and_windows),
    ("pane-io-and-detach", pane_io_and_detach),
)
