"""Serial-console runtime checks for mc and its bundled mcedit."""


def installation(shell):
    version = shell.command("mc --version")
    if "Midnight Commander 4.8.33" not in version or "builtin editor" not in version:
        raise AssertionError(f"unexpected mc build: {version[-500:]!r}")
    for path in ("/usr/bin/mc", "/usr/bin/mcedit", "/usr/libexec/mc/extfs.d/uzip"):
        shell.command(f"test -x {path}")
    shell.command("test -f /usr/etc/mc/mc.ext.ini")


def file_manager(shell):
    shell.command("mkdir -p /tmp/sbuild-mc-dir/sub")
    shell.command("printf 'MC_FILE_READY\\n' > /tmp/sbuild-mc-dir/sub/file.txt")
    try:
        shell.interactive(
            "mc -P /tmp/sbuild-mc-pwd /tmp/sbuild-mc-dir /tmp/sbuild-mc-dir",
            "Quit",
            ("\x1b[B", "\r", "\x1b[21~"),
            pause=1,
        )
        shell.command("grep -q '^/tmp/sbuild-mc-dir/sub$' /tmp/sbuild-mc-pwd")
        shell.command("grep -q '^MC_FILE_READY$' /tmp/sbuild-mc-dir/sub/file.txt")
    finally:
        if shell.at_prompt:
            shell.command("rm -rf /tmp/sbuild-mc-dir /tmp/sbuild-mc-pwd")


def editor_save_and_reopen(shell):
    shell.command("rm -f /tmp/sbuild-edit.txt")
    try:
        shell.interactive(
            "mcedit /tmp/sbuild-edit.txt",
            "Save",
            ("OK\r", "\x1b[21~", "y"),
            pause=2,
        )
        shell.command("grep -q '^OK$' /tmp/sbuild-edit.txt")
        shell.interactive("mcedit /tmp/sbuild-edit.txt", "OK", ("\x1b[21~",), pause=2)
    finally:
        if shell.at_prompt:
            shell.command("rm -f /tmp/sbuild-edit.txt")


CASES = (
    ("installation", installation),
    ("file-manager", file_manager),
    ("editor-save-and-reopen", editor_save_and_reopen),
)
