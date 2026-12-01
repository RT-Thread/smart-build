"""Full-screen application lifecycle without replacing terminal input with control calls."""

import shlex
import re

from .core import GUEST_ROOT


class Application:
    def __init__(self, run, identifier, program, arguments, *, config=None):
        self.run, self.console, self.guest = run, run.console, run.guest
        self.directory = f"{GUEST_ROOT}/{identifier}"
        self.program, self.arguments, self.config = program, arguments, config
        self.running = False
        self.guest.command(f"mkdir -p {self.directory}/home/.config/mc")

    def __enter__(self):
        if self.config is not None:
            self.guest.command("printf %s " + shlex.quote(self.config) +
                               f" > {self.directory}/home/.config/mc/ini")
        command = shlex.join([self.program, *self.arguments])
        script = (f"echo $$ > {self.directory}/pid\n"
                  f"export HOME={self.directory}/home XDG_CONFIG_HOME={self.directory}/home/.config\n"
                  "export TERM=xterm-256color LC_ALL=C\n"
                  f"exec {command}\n")
        encoded = script.replace("\\", "\\\\").replace("\n", "\\n")
        self.guest.command("printf %b " + shlex.quote(encoded) +
                           f" > {self.directory}/start")
        self.console.type(f"sh {self.directory}/start\r")
        self.running = True
        self.console.wait("Quit")
        self.console.settle()
        self.console.checkpoint(self.program + "-opened")
        return self

    def quit(self):
        self.console.key("f10")
        self.console.wait(lambda screen: screen["buffer"] == "normal")
        self.console.settle()
        self.running = False

    def save(self, path, expected):
        self.console.key("f2")
        self.console.wait("Confirm save file:")
        self.console.checkpoint("editor-save-confirmation")
        self.console.key("enter")
        self.console.wait(lambda screen: "Confirm save file:" not in "\n".join(screen["lines"]) and
                          re.search(r"\[.M..\]", screen["lines"][0]) is None)
        self.guest.equal(path, expected)
        self.console.checkpoint("editor-saved")

    def __exit__(self, exception_type, exception, traceback):
        if exception_type:
            self.console.checkpoint(self.program + "-failure-before-cleanup")
        if self.running and not self.console.failed:
            try:
                pid = self.guest.read(self.directory + "/pid").strip()
                if not pid.isdigit():
                    raise RuntimeError("invalid recorded application PID")
                self.guest.command("kill -TERM " + pid.decode() + " 2>/dev/null || true")
                self.console.settle()
            except Exception as exc:
                self.console.event("cleanup-error", component=self.program, reason=str(exc))
                if exception_type is None:
                    raise


def editor(run, identifier, data=b"", filename="file.txt", **kwargs):
    directory = f"{GUEST_ROOT}/{identifier}"
    run.guest.command(f"mkdir -p {directory}")
    # Hex escapes preserve arbitrary fixture bytes and never evaluate file contents.
    path = directory + "/" + filename
    escaped = "".join(f"\\{byte:03o}" for byte in data)
    # RT-Thread msh has a smaller command-line buffer than the host control
    # protocol.  Keep each printf well below that limit; the operation remains
    # deterministic and is recorded as separate control events.
    chunks = [escaped[index:index + 128] for index in range(0, len(escaped), 128)] or [""]
    for index, chunk in enumerate(chunks):
        redirect = ">" if index == 0 else ">>"
        run.guest.command("printf '" + chunk + "' " + redirect + " " + shlex.quote(path))
    return Application(run, identifier, "mcedit", [path], **kwargs), path
