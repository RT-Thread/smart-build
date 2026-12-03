import os

from smart_build.domains.image import IMAGE_BLOCK, _image_size


def _make_rootfs(tmp_path, file_sizes, symlink_count=0, symlink_target=None):
    rootfs = tmp_path / "rootfs"
    rootfs.mkdir()
    for name, size in file_sizes.items():
        path = rootfs / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\0" * size)
    if symlink_count:
        target = symlink_target or next(iter(file_sizes))
        for index in range(symlink_count):
            (rootfs / f"applet{index}").symlink_to(target)
    return rootfs


def test_image_size_fixed_mode_ignores_content(tmp_path):
    rootfs = _make_rootfs(tmp_path, {"app": 32 * IMAGE_BLOCK})
    size = _image_size(rootfs, configured_size_mb=16, size_mode="fixed")
    assert size == 16 * IMAGE_BLOCK


def test_image_size_expandable_counts_file_content(tmp_path):
    rootfs = _make_rootfs(tmp_path, {"app": 8 * IMAGE_BLOCK})
    size = _image_size(rootfs, configured_size_mb=16, size_mode="expandable")
    # content * 4 + 8MB, rounded up to whole MB
    expected = 32 * IMAGE_BLOCK + 8 * IMAGE_BLOCK
    assert size == expected


def test_image_size_expandable_respects_configured_minimum(tmp_path):
    rootfs = _make_rootfs(tmp_path, {"tiny": 128})
    size = _image_size(rootfs, configured_size_mb=64, size_mode="expandable")
    assert size == 64 * IMAGE_BLOCK


def test_image_size_expandable_counts_symlink_by_link_length(tmp_path):
    # A busybox-style rootfs has hundreds of applet symlinks pointing at one
    # binary; each link must count as its own path length, not the target size.
    rootfs = _make_rootfs(
        tmp_path,
        {"bin/busybox": 4 * IMAGE_BLOCK},
        symlink_count=300,
        symlink_target="bin/busybox",
    )
    size = _image_size(rootfs, configured_size_mb=16, size_mode="expandable")
    link_bytes = 300 * len(os.readlink(rootfs / "applet0"))
    content = 4 * IMAGE_BLOCK + link_bytes
    expected = ((content * 4 + 8 * IMAGE_BLOCK + IMAGE_BLOCK - 1) // IMAGE_BLOCK) * IMAGE_BLOCK
    assert size == expected
    # 300 symlinks following the target would have inflated content by 1.2GB.
    assert size < 64 * IMAGE_BLOCK
