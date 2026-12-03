"""Compile poll's actual descriptor dispatch against both DFS contracts."""

from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.parametrize("version", [1, 2])
def test_poll_uses_the_active_file_operations(tmp_path, version):
    source = Path(__file__).resolve().parents[1] / "rt-thread/components/libc/posix/io/poll/poll.c"
    compiler = shutil.which("cc")
    if not source.is_file() or not compiler:
        pytest.skip("requires local poll sources and a host compiler")
    text = source.read_text()
    start = text.index("static int do_pollfd(")
    function = text[start:text.index("\n/**", start)]
    prefix = r'''
#include <assert.h>
#include <poll.h>
#define RT_NULL ((void *)0)
#define POLLMASK_DEFAULT (POLLIN | POLLOUT)
typedef struct { int _key; } rt_pollreq_t;
struct dfs_file;
struct dfs_file_ops { int (*poll)(struct dfs_file *, rt_pollreq_t *); };
struct dfs_vnode { const struct dfs_file_ops *fops; };
struct dfs_file { const struct dfs_file_ops *fops; struct dfs_vnode *vnode; };
static struct dfs_file files[4];
static struct dfs_file *fd_get(int fd) { return fd >= 0 && fd < 4 ? &files[fd] : RT_NULL; }
static int calls, custom_result;
static int custom_poll(struct dfs_file *file, rt_pollreq_t *req)
{ assert(file == &files[1]); assert(req->_key == (POLLIN | POLLERR | POLLHUP)); ++calls; return custom_result; }
'''
    main = r'''
int main(void)
{
    struct dfs_file_ops regular = {0}, custom = {custom_poll};
    struct dfs_vnode regular_node = {&regular}, custom_node = {&custom};
    struct pollfd p = {0, POLLIN | POLLOUT, 0};
    rt_pollreq_t req = {0};
    files[0].fops = &regular;
    files[1].fops = &custom;
    files[2].fops = &regular;
#ifndef RT_USING_DFS_V2
    files[0].vnode = &regular_node;
    files[1].vnode = &custom_node;
    files[2].vnode = &regular_node;
#else
    /* Regular DFS v2 files need not have vnode->fops. */
    regular_node.fops = RT_NULL;
    files[0].vnode = &regular_node;
#endif
    assert(do_pollfd(&p, &req) == (POLLIN | POLLOUT));
    p.fd = 1; p.events = POLLIN; custom_result = POLLIN | POLLHUP;
    assert(do_pollfd(&p, &req) == (POLLIN | POLLHUP) && calls == 1);
    custom_result = -5;
    assert(do_pollfd(&p, &req) == -5 && p.revents == 0);
    p.fd = 2; p.events = POLLOUT;
    assert(do_pollfd(&p, &req) == POLLOUT);
    p.fd = 3;
    assert(do_pollfd(&p, &req) == POLLNVAL);
    p.fd = 100;
    assert(do_pollfd(&p, &req) == POLLNVAL);
    p.fd = -1;
    assert(do_pollfd(&p, &req) == 0 && p.revents == 0);
    return 0;
}
'''
    path = tmp_path / "poll.c"
    path.write_text(prefix + function + main)
    binary = tmp_path / "poll"
    options = ["-DRT_USING_DFS_V2"] if version == 2 else []
    subprocess.run([compiler, "-std=c89", *options, str(path), "-o", str(binary)], check=True, capture_output=True)
    subprocess.run([str(binary)], cwd=tmp_path, check=True, capture_output=True)
