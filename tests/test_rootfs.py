import json
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

from smart_build.domains.ipkg import PackageFile, create_ipkg
from smart_build.domains.rootfs import rootfs_stage_task
from smart_build.paths import BuildPaths


class FakeToolchain:
    def __init__(self, root):
        self.root = Path(root)
        self.target = "riscv64-linux-musleabi"
        self.loader = self.root / "ld-musl-riscv64-sf.so.1"
        self.libc = self.root / "libc.so"
        self.libgcc_runtime = self.root / "libgcc_s.so.1"
        self.libatomic_runtime = self.root / "libatomic.so.1"
        self.libstdcxx_runtime = self.root / "libstdc++.so.6"

    def compile_env(self):
        return {}

    def manifest_record(self):
        return {
            "root": str(self.root),
            "target": self.target,
            "loader": str(self.loader),
            "libc": str(self.libc),
            "libgcc_runtime": str(self.libgcc_runtime),
            "libatomic_runtime": str(self.libatomic_runtime),
            "libstdcxx_runtime": str(self.libstdcxx_runtime),
        }


def _runtime_package(tmp_path):
    package_source = tmp_path / "package-source"
    package_source.mkdir()
    files = []
    for name, payload in (
        ("libfoo.so", b"linker name\n"),
        ("libfoo.so.1", b"soname\n"),
        ("libfoo.so.1.2.3", b"versioned\n"),
    ):
        source = package_source / name
        source.write_bytes(payload)
        files.append(PackageFile(source=source, path=f"/usr/lib/{name}", mode=0o755))
    header = package_source / "foo.h"
    header.write_text("#define FOO 1\n", encoding="utf-8")
    files.append(PackageFile(source=header, path="/usr/include/foo.h", mode=0o644))
    static = package_source / "libfoo.a"
    static.write_bytes(b"archive\n")
    files.append(PackageFile(source=static, path="/usr/lib/libfoo.a", mode=0o644))

    package = tmp_path / "foo.ipk"
    create_ipkg(
        package,
        package="foo",
        version="1.0",
        architecture="riscv64",
        depends="",
        description="shared library test package",
        files=files,
    )
    return package


def test_rootfs_stage_installs_toolchain_runtime_and_all_shared_library_variants(tmp_path):
    paths = BuildPaths.for_machine("test-machine", root=tmp_path)
    toolchain_root = tmp_path / "toolchain" / "riscv64-linux-musleabi" / "lib"
    toolchain_root.mkdir(parents=True)
    for name in (
        "ld-musl-riscv64-sf.so.1",
        "libc.so",
        "libgcc_s.so.1",
        "libatomic.so.1",
        "libstdc++.so.6",
    ):
        (toolchain_root / name).write_bytes(name.encode("ascii"))

    toolchain = FakeToolchain(toolchain_root)
    package = _runtime_package(tmp_path)
    package_task = SimpleNamespace(
        id="ipkg:foo:package",
        outputs=(package,),
        manifest_fields={
            "package": {
                "name": "foo",
                "version": "1.0",
                "install_path": "/usr/lib/libfoo.so",
            }
        },
    )
    task = rootfs_stage_task(paths, [package_task], toolchain=toolchain)

    assert task.executor(task, StringIO()) == 0

    rootfs = paths.staging_dir / "rootfs-minimal"
    for name in (
        "ld-musl-riscv64-sf.so.1",
        "libc.so",
        "libgcc_s.so.1",
        "libatomic.so.1",
        "libstdc++.so.6",
    ):
        assert (rootfs / "lib" / name).is_file()
    for name in ("libfoo.so", "libfoo.so.1", "libfoo.so.1.2.3"):
        assert (rootfs / "usr/lib" / name).is_file()
    assert not (rootfs / "usr/include/foo.h").exists()
    assert not (rootfs / "usr/lib/libfoo.a").exists()

    manifest = json.loads((paths.staging_dir / "rootfs-minimal.manifest.json").read_text(encoding="utf-8"))
    manifest_paths = {entry["path"] for entry in manifest["entries"]}
    assert {"lib/" + name for name in (
        "ld-musl-riscv64-sf.so.1",
        "libc.so",
        "libgcc_s.so.1",
        "libatomic.so.1",
        "libstdc++.so.6",
    )}.issubset(manifest_paths)
    assert {"usr/lib/" + name for name in ("libfoo.so", "libfoo.so.1", "libfoo.so.1.2.3")}.issubset(
        manifest_paths
    )
