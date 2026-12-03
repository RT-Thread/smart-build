from io import StringIO

from smart_build.domains.busybox import busybox_stage_rootfs_task
from smart_build.paths import BuildPaths


def test_busybox_rootfs_installs_executable_init_script(tmp_path):
    paths = BuildPaths.for_machine("test-machine", root=tmp_path)
    source_install = paths.work_dir / "busybox" / "busybox-1.35.0" / "install"
    source_install.mkdir(parents=True)
    package_conf = tmp_path / "packages" / "busybox" / "conf"
    package_conf.mkdir(parents=True)
    (package_conf / "inittab").write_text("::sysinit:/etc/init.d/rcS\n", encoding="utf-8")
    (package_conf / "rcS").write_text(
        "#!/bin/sh\nmkdir -p /dev/shm\nmount -t tmp tmp /dev/shm\n",
        encoding="utf-8",
    )
    paths.ensure_execution_dirs()

    task = busybox_stage_rootfs_task(paths)
    assert task.executor(task, StringIO()) == 0

    init_script = paths.staging_dir / "rootfs-busybox" / "etc" / "init.d" / "rcS"
    assert init_script.stat().st_mode & 0o777 == 0o755
    assert "mount -t tmp tmp /dev/shm" in init_script.read_text(encoding="utf-8")


def test_busybox_build_fingerprints_reference_config_not_working_copy(tmp_path):
    from smart_build.domains.busybox import busybox_build_task, busybox_config_path

    paths = BuildPaths.for_machine("test-machine", root=tmp_path)
    paths.ensure_execution_dirs()
    config = busybox_config_path(paths)
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text("CONFIG_EXAMPLE=y\n", encoding="utf-8")

    class _Toolchain:
        target = "riscv64-linux-musleabi"
        prefix = "riscv64-linux-musleabi-"
        root = tmp_path / "toolchain"
        bin_dir = root / "bin"

        def compile_env(self):
            return {"PATH": str(self.bin_dir), "CROSS_COMPILE": self.prefix}

        def manifest_record(self):
            return {"id": "test-gcc", "target": self.target, "prefix": self.prefix}

    task = busybox_build_task(paths, toolchain=_Toolchain(), jobs=1)
    # `make oldconfig` rewrites source/.config in place; only the reference
    # config may enter the cache signature.
    assert config in task.inputs
    assert task.workdir / ".config" not in task.inputs
