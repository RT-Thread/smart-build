from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

from smart_build.domains.package import _is_executable_output_path, _python_install_files
from smart_build.package_metadata import package_description_path


def test_mc_package_installs_runtime_data_directories():
    path = package_description_path(Path(__file__).resolve().parents[1], "mc")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    outputs = data["build"]["python"]["outputs"]
    assert "/usr/bin" in outputs
    assert "/usr/etc/mc" in outputs
    assert "/usr/libexec/mc" in outputs
    assert "/usr/share/mc" in outputs


def test_mc_package_avoids_toolchain_rpath_from_libatomic():
    path = Path(__file__).resolve().parents[1] / "packages" / "mc" / "sbuild.py"
    text = path.read_text(encoding="utf-8")
    assert "-l:libatomic.so.1" in text
    assert "-lz -latomic" not in text


def test_mc_package_does_not_start_a_default_subshell_on_rt_thread():
    path = Path(__file__).resolve().parents[1] / "packages" / "mc" / "sbuild.py"
    assert '"--with-subshell=optional"' in path.read_text(encoding="utf-8")


def test_libexec_helpers_keep_executable_mode(tmp_path):
    staged = tmp_path / "stage"
    helper = staged / "usr/libexec/mc/extfs.d/uzip"
    config = staged / "usr/etc/mc/sfs.ini"
    helper.parent.mkdir(parents=True)
    config.parent.mkdir(parents=True)
    helper.write_text("#!/bin/sh\n", encoding="utf-8")
    config.write_text("[sfs]\n", encoding="utf-8")

    files = {
        item["path"]: item
        for item in _python_install_files(
            staged,
            [
                Path("usr/etc/mc"),
                Path("usr/libexec/mc"),
            ],
        )
    }
    assert files["/usr/libexec/mc/extfs.d/uzip"]["mode"] == 0o755
    assert files["/usr/etc/mc/sfs.ini"]["mode"] == 0o644
    assert _is_executable_output_path("/usr/libexec/mc/cons.saver")
    assert not _is_executable_output_path("/usr/share/mc/mc.charsets")


@pytest.mark.parametrize("extended", [False, True])
def test_mc_translates_extended_terminfo_keys_without_fixed_numeric_codes(tmp_path, extended):
    compiler = shutil.which("cc")
    if not compiler:
        pytest.skip("requires a host C compiler")
    root = Path(__file__).resolve().parents[1]
    metadata = yaml.safe_load((root / "packages/mc/package.yaml").read_text())
    name = "patches/mc-4.8.33-extended-keys.patch"
    assert name in metadata["source"]["local_files"]
    assert name in metadata["source"]["patches"]
    patch = (root / "packages/mc" / name).read_text()
    block = "\n".join(line[1:] for line in patch.splitlines()
                      if line.startswith("+") and not line.startswith("+++"))
    prefix = r'''
#include <assert.h>
#include <stddef.h>
#include <string.h>
#define KEY_MAX 511
#define KEY_M_MASK 0x7000
#define KEY_M_CTRL 0x4000
typedef struct { int code; const char *seq; int action; } key_define_t;
'''
    if extended:
        prefix += r'''
#define NCURSES_EXT_FUNCS 1
static int offset;
static const key_define_t xterm_key_defines[] = {
    {KEY_M_CTRL | 262, "\033[1;5H", 0},
    {KEY_M_CTRL | 360, "\033[1;5F", 0}, {0, NULL, 0}
};
static int key_defined(const char *seq)
{
    return (strcmp(seq, "\033[1;5H") == 0 ? 544 : 539) + offset;
}
'''
    source = prefix + '''
static unsigned int normalize(int code)
{
    unsigned int c = code & ~KEY_M_MASK, mod = code & KEY_M_MASK;
''' + block + r'''
    return c | mod;
}
int main(void)
{
    assert(normalize('H') == 'H');
    assert(normalize(262) == 262);
    assert(normalize(410) == 410);
    assert(normalize(KEY_M_CTRL | 360) == (KEY_M_CTRL | 360));
'''
    if extended:
        source += r'''
    assert(normalize(539) == (KEY_M_CTRL | 360));
    assert(normalize(544) == (KEY_M_CTRL | 262));
    assert(normalize(700) == 700);
    offset = 50;
    assert(normalize(539) == 539);
    assert(normalize(589) == (KEY_M_CTRL | 360));
    assert(normalize(594) == (KEY_M_CTRL | 262));
'''
    else:
        source += "    assert(normalize(539) == 539);\n"
    source += "    return 0;\n}\n"
    path = tmp_path / "keys.c"
    path.write_text(source)
    executable = tmp_path / "keys"
    subprocess.run([compiler, "-std=c89", "-Wall", "-Werror", str(path), "-o", str(executable)],
                   check=True, capture_output=True)
    subprocess.run([str(executable)], check=True, capture_output=True)
