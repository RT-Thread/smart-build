from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import subprocess

import pytest


def _load_tmux_sbuild():
    script = Path(__file__).resolve().parents[1] / "packages" / "tmux" / "sbuild.py"
    spec = spec_from_file_location("tmux_sbuild", script)
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("version", "compat_enabled"),
    [((1, 2, 5), True), ((1, 2, 6), False)],
)
def test_tmux_sbuild_disables_host_pkg_config(tmp_path, monkeypatch, version, compat_enabled):
    module = _load_tmux_sbuild()
    monkeypatch.setattr(module, "target_musl_version", lambda _: version)

    source = tmp_path / "source"
    work = tmp_path / "work"
    stage = tmp_path / "stage"
    packages_stage = tmp_path / "staging"
    source.mkdir()
    (source / "compat").mkdir()
    (source / "tmux-3.3a.patch").write_text("", encoding="utf-8")
    for name in (
        "tmux-ncurses-dll.h",
        "tmux-ncurses.h",
        "tmux-term.h",
        "tmux-unctrl.h",
    ):
        (source / name).write_text("/* stub */\n", encoding="utf-8")

    ncurses_lib = packages_stage / "ncurses" / "usr" / "lib"
    libevent_lib = packages_stage / "libevent" / "usr" / "lib"
    ncurses_lib.mkdir(parents=True)
    libevent_lib.mkdir(parents=True)
    (ncurses_lib / "libncurses.a").write_text("", encoding="utf-8")
    (libevent_lib / "libevent.a").write_text("", encoding="utf-8")

    monkeypatch.setenv("SMART_BUILD_SOURCE_DIR", str(source))
    monkeypatch.setenv("SMART_BUILD_WORK_DIR", str(work))
    monkeypatch.setenv("SMART_BUILD_STAGE_DIR", str(stage))
    monkeypatch.setenv("SMART_BUILD_PACKAGES_STAGING_DIR", str(packages_stage))
    monkeypatch.setenv("SMART_BUILD_TARGET", "aarch64-linux-musleabi")

    commands = []

    def fake_run(command, cwd, env=None, check=False, text=False, stdout=None, stderr=None):
        commands.append((tuple(command), Path(cwd), dict(env or {})))
        if command[:2] == ["make", "install"]:
            dest = Path(env["SMART_BUILD_WORK_DIR"]) / "dest" / "usr" / "bin"
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "tmux").write_text("tmux", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert module.main() == 0

    configure_env = next(
        env
        for command, _, env in commands
        if command and command[0].endswith("configure")
    )
    assert configure_env["PKG_CONFIG"] == "false"
    assert configure_env["LIBS"] == "-levent -lncurses"
    assert ("-DTMUX_MUSL_PIPE2_COMPAT=1" in configure_env["CPPFLAGS"]) == compat_enabled


def test_tmux_sbuild_reads_musl_version_from_target_archive(tmp_path, monkeypatch):
    module = _load_tmux_sbuild()
    libc = tmp_path / "libc.a"
    libc.touch()
    monkeypatch.setenv("CC", "/target/bin/cc")
    monkeypatch.setenv("AR", "/target/bin/ar")
    monkeypatch.setenv("READELF", "/target/bin/readelf")
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        if command[0].endswith("/cc"):
            return subprocess.CompletedProcess(command, 0, f"{libc}\n", "")
        if command[0].endswith("/ar"):
            return subprocess.CompletedProcess(command, 0, b"object", b"")
        if "-S" in command:
            return subprocess.CompletedProcess(
                command, 0,
                "  [ 4] .rodata.__libc_version PROGBITS 0000000000000000 000040\n", "",
            )
        return subprocess.CompletedProcess(
            command, 0,
            "String dump of section '.rodata.__libc_version':\n"
            "  [     0]  1.2.5\n", "",
        )

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert module.target_musl_version(tmp_path) == (1, 2, 5)
    assert commands[0] == ["/target/bin/cc", "-print-file-name=libc.a"]
    assert commands[1] == ["/target/bin/ar", "p", str(libc), "version.o"]
    assert commands[2][:3] == ["/target/bin/readelf", "-W", "-S"]
    # AArch64 musl names the section .rodata.__libc_version, RISC-V .srodata.
    assert commands[3][:3] == ["/target/bin/readelf", "-p", ".rodata.__libc_version"]
    assert Path(commands[3][3]).parent == tmp_path


def test_tmux_patch_accepts_existing_socket_directory_without_realpath():
    patch = (
        Path(__file__).resolve().parents[1]
        / "packages"
        / "tmux"
        / "patches"
        / "tmux-3.3a.patch"
    ).read_text(encoding="utf-8")

    assert "stat(expanded, &sb)" in patch
    assert "!S_ISDIR(sb.st_mode)" in patch


def test_tmux_patch_serializes_rtthread_control_messages_without_default_logging():
    patch = (
        Path(__file__).resolve().parents[1]
        / "packages"
        / "tmux"
        / "patches"
        / "tmux-3.3a.patch"
    ).read_text(encoding="utf-8")

    assert "msg.msg_iov = &iov;" in patch
    assert "msg.msg_iovlen = 1;" in patch
    assert "usleep(10000);" in patch
    assert "log_level = 2;" not in patch


def test_tmux_patch_uses_select_for_rtthread_pty_events():
    patch = (
        Path(__file__).resolve().parents[1]
        / "packages"
        / "tmux"
        / "patches"
        / "tmux-3.3a.patch"
    ).read_text(encoding="utf-8")

    assert 'setenv("EVENT_NOPOLL", "1", 1);' in patch
    assert 'unsetenv("EVENT_NOPOLL");' in patch
    assert "bufferevent_enable(wp->event, EV_READ);" in patch


def test_tmux_string_capabilities_use_typed_arguments_and_handle_invalid_caps(tmp_path):
    import shutil
    compiler = shutil.which("cc")
    if not compiler:
        pytest.skip("requires a host C compiler")
    root = Path(__file__).resolve().parents[1]
    patch = (root / "packages/tmux/patches/tmux-3.3a.patch").read_text()
    hunk = patch.split("--- tmux-3.3a/tty-term.c", 1)[1].split("@@", 2)[2]
    restored = "\n".join(line[1:] for line in hunk.splitlines() if line.startswith(("+", " ")))
    restored = "const char *\n" + restored.rsplit("\nint", 1)[0]
    prefix = r'''
#include <stdarg.h>
#include <assert.h>
#include <stddef.h>
#include <string.h>
struct tty_term { int invalid; };
enum tty_code_code { CAP };
static const char *tty_term_string(struct tty_term *term, enum tty_code_code code)
{ (void)code; return term->invalid ? "invalid" : "capability"; }
static char *tiparm_s(int count, int mask, const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    assert(count == 1 || count == 2);
    assert(mask == (count == 1 ? 1 : 3));
    assert(strcmp(va_arg(ap, char *), count == 1 ? "style" : "") == 0);
    if (count == 2) assert(strcmp(va_arg(ap, char *), "payload") == 0);
    va_end(ap);
    return strcmp(format, "invalid") == 0 ? NULL : "expanded";
}
'''
    main = r'''
int main(void)
{
    struct tty_term term = {0};
    assert(strcmp(tty_term_ptr1(&term, CAP, "style"), "expanded") == 0);
    assert(strcmp(tty_term_ptr2(&term, CAP, "", "payload"), "expanded") == 0);
    term.invalid = 1;
    assert(strcmp(tty_term_ptr1(&term, CAP, "style"), "") == 0);
    assert(strcmp(tty_term_ptr2(&term, CAP, "", "payload"), "") == 0);
    return 0;
}
'''
    source = tmp_path / "termcap.c"
    source.write_text(prefix + restored + main)
    executable = tmp_path / "termcap"
    subprocess.run([compiler, "-std=c99", "-Wall", "-Werror", str(source), "-o", str(executable)],
                   check=True, capture_output=True)
    subprocess.run([str(executable)], check=True, capture_output=True)
