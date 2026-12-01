"""Compile the actual local DFS timestamp implementation against a host fixture."""

from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.parametrize("original", [False, True], ids=["fixed", "original-reproduces"])
def test_explicit_mtime_now_and_omit(tmp_path, original):
    source = Path(__file__).resolve().parents[1] / "rt-thread/components/dfs/dfs_v2/src/dfs_posix.c"
    compiler = shutil.which("cc")
    if not source.is_file() or not compiler:
        pytest.skip("requires local RT-Thread DFS sources and a host compiler")
    text = source.read_text()
    function = text[text.index("int utimensat("):text.index("\n/**", text.index("int utimensat("))]
    if original:
        function = function.replace("UTIME_OMIT != __times[1].tv_nsec", "UTIME_OMIT == __times[1].tv_nsec")
    prefix = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <sys/stat.h>
#include <time.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#define RT_NULL NULL
#define DFS_PATH_MAX 1024
#define ATTR_ATIME_SET 1
#define ATTR_MTIME_SET 2
#define rt_malloc malloc
#define rt_free free
#define rt_set_errno(e) ((void)(e))
struct dfs_file { void *vnode; void *dentry; };
struct dfs_attr { unsigned ia_valid; struct timespec ia_atime, ia_mtime; mode_t st_mode; };
static struct dfs_attr observed;
static int fixture_stat(const char *p, struct stat *s)
{ (void)p; memset(s, 0, sizeof(*s)); s->st_mode = S_IFREG | 0644; return 0; }
#define stat(p,s) fixture_stat(p,s)
#define dfs_file_lstat fixture_stat
#define dfs_file_stat fixture_stat
static struct dfs_file *fd_get(int fd) { (void)fd; return NULL; }
static char *dfs_dentry_full_path(void *p) { (void)p; return NULL; }
static int dfs_file_readlink(const char *p, char *b, size_t n)
{ (void)p; (void)b; (void)n; return -1; }
static int dfs_file_setattr(const char *p, const struct dfs_attr *a)
{ (void)p; observed = *a; return 0; }
time_t time(time_t *p) { if(p) *p = 999999; return 999999; }
'''
    main = r'''
int main(void)
{
    struct timespec times[2] = {{119, 0}, {223, 0}};
    assert(utimensat(AT_FDCWD, "/fixture", times, 0) == 0);
    assert(observed.ia_valid == (ATTR_ATIME_SET | ATTR_MTIME_SET));
    assert(observed.ia_atime.tv_sec == 119);
    assert(observed.ia_mtime.tv_sec == 223);
    times[0].tv_nsec = UTIME_NOW; times[1].tv_nsec = UTIME_NOW;
    assert(utimensat(AT_FDCWD, "/fixture", times, 0) == 0);
    assert(observed.ia_atime.tv_sec == 999999 && observed.ia_mtime.tv_sec == 999999);
    times[0].tv_nsec = 0; times[1].tv_nsec = UTIME_OMIT;
    assert(utimensat(AT_FDCWD, "/fixture", times, 0) == 0);
    assert(observed.ia_valid == ATTR_ATIME_SET);
    times[0].tv_nsec = UTIME_OMIT; times[1].tv_nsec = 0;
    assert(utimensat(AT_FDCWD, "/fixture", times, 0) == 0);
    assert(observed.ia_valid == ATTR_MTIME_SET && observed.ia_mtime.tv_sec == 223);
    return 0;
}
'''
    harness = tmp_path / "utimensat.c"
    harness.write_text(prefix + function + main)
    binary = tmp_path / "utimensat"
    subprocess.run([compiler, "-std=c99", str(harness), "-o", str(binary)], check=True, capture_output=True)
    result = subprocess.run([str(binary)], cwd=tmp_path, capture_output=True)
    assert (result.returncode != 0) == original, result.stderr.decode()
