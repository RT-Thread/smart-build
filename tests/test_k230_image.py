import gzip
import hashlib
import io
import struct
from pathlib import Path

import pytest

from smart_build.domains import k230_image
from smart_build.errors import SmartBuildError
from smart_build.machines import load_machine
from smart_build.paths import BuildPaths


MACHINE_NAME = "k230"
SPL_OFFSET = 0x100000
ENV_OFFSET = 0x1E0000
ENV_SIZE = 0x10000
UBOOT_OFFSET = 0x200000
RTT_OFFSET = 10 * 1024 * 1024
RTT_SIZE = 4 * 1024 * 1024
ROOTFS_OFFSET = 16 * 1024 * 1024
PAYLOAD_OFFSET = 0x20000
SDCARD_IMAGE_BASENAME = f"{MACHINE_NAME}-sdcard.img"
SDCARD_IMAGE_OUTPUT_NAMES = (
    SDCARD_IMAGE_BASENAME,
    f"{SDCARD_IMAGE_BASENAME}.gz",
    f"{SDCARD_IMAGE_BASENAME}.sha256",
    f"{SDCARD_IMAGE_BASENAME}.manifest.txt",
)


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _project(tmp_path):
    root = tmp_path / "project"
    board = root / "boards" / MACHINE_NAME
    firmware = board / "firmware"
    firmware.mkdir(parents=True)

    boot_prefix = bytes(ROOTFS_OFFSET)
    with gzip.GzipFile(filename=str(firmware / "boot-prefix.img.gz"), mode="wb", mtime=0) as handle:
        handle.write(boot_prefix)
    components = {
        "boot_prefix": (firmware / "boot-prefix.img.gz").read_bytes(),
        "spl": b"spl-component",
        "uboot": b"uboot-component",
        "env": b"env-component",
        "opensbi": b"opensbi-prefix",
    }
    for name in ("spl", "uboot", "env", "opensbi"):
        (firmware / f"{name}.bin").write_bytes(components[name])

    (board / "board.yaml").write_text(
        f"""schema_version: 1
kind: board
name: {MACHINE_NAME}
version: 0.1.0
arch: riscv64
bsp: k230
kernel_defconfig: kernel_defconfig
toolchain:
  package: riscv64-linux-musleabi-gcc-latest
  version: 12.2.0
  target: riscv64-linux-musleabi
  prefix: riscv64-linux-musleabi-
sdcard_image:
  type: k230
  firmware:
    boot_prefix:
      path: firmware/boot-prefix.img.gz
      sha256: {_sha256(components['boot_prefix'])}
      compression: gzip
      size: 16M
    spl:
      path: firmware/spl.bin
      sha256: {_sha256(components['spl'])}
    uboot:
      path: firmware/uboot.bin
      sha256: {_sha256(components['uboot'])}
    env:
      path: firmware/env.bin
      sha256: {_sha256(components['env'])}
    opensbi:
      path: firmware/opensbi.bin
      sha256: {_sha256(components['opensbi'])}
      payload_offset: 0x20000
  layout:
    toc_offset: 0xe0000
    spl_offset: 0x100000
    uboot_env_offset: 0x1e0000
    uboot_env_size: 0x10000
    uboot_offset: 0x200000
    rtt_offset: 10M
    rtt_size: 4M
    rtt_boot: 0x3
    rootfs_offset: 16M
    rootfs_partition_type: 0x83
""",
        encoding="utf-8",
    )
    (board / "defconfig").write_text(f"MACHINE={MACHINE_NAME}\nROOTFS=basic\n", encoding="utf-8")
    (board / "kernel_defconfig").write_text("# test\n", encoding="utf-8")
    component_paths = {name: firmware / f"{name}.bin" for name in ("spl", "uboot", "env", "opensbi")}
    component_paths["boot_prefix"] = firmware / "boot-prefix.img.gz"
    return root, component_paths


def _task(tmp_path, *, rootfs=True):
    root, components = _project(tmp_path)
    paths = BuildPaths.for_machine(MACHINE_NAME, root=root)
    paths.ensure_execution_dirs()
    machine = load_machine(root, MACHINE_NAME)
    (paths.images_dir / "rtthread.bin").write_bytes(b"new-kernel")
    rootfs_image = None
    if rootfs:
        rootfs_image = paths.images_dir / "rootfs.img"
        rootfs_image.write_bytes(b"rootfs-bytes")
    task = k230_image.create_task(
        paths,
        machine,
        rootfs_image=rootfs_image,
        rootfs_task_ids=("rootfs:image",) if rootfs else (),
    )
    return task, paths, components


def test_sdcard_image_task_shape(tmp_path):
    task, paths, components = _task(tmp_path)

    assert task.id == "sdcard:image"
    assert task.domain == "image"
    assert task.action == "sdcard"
    assert task.run_class == "serial"
    assert task.cache_policy == "never"
    assert task.deps == ("kernel:build", "rootfs:image")
    assert set(task.inputs[:5]) == {components["spl"], components["uboot"], components["env"], components["opensbi"], components["boot_prefix"]}
    assert [output.name for output in task.outputs] == list(SDCARD_IMAGE_OUTPUT_NAMES)
    assert all(output.parent == paths.images_dir for output in task.outputs)
    assert task.manifest_fields["sdcard_image"]["rootfs_offset"] == "16M"


def test_sdcard_image_is_assembled_from_board_components(tmp_path):
    task, paths, components = _task(tmp_path)

    assert task.executor(task, io.StringIO()) == 0
    image = paths.images_dir / SDCARD_IMAGE_BASENAME
    assert image.is_file()
    assert image.stat().st_size == k230_image._align(ROOTFS_OFFSET + len(b"rootfs-bytes"), 512)
    assert image.read_bytes()[ROOTFS_OFFSET:] == b"rootfs-bytes" + bytes(
        image.stat().st_size - ROOTFS_OFFSET - len(b"rootfs-bytes")
    )
    assert image.read_bytes()[SPL_OFFSET : SPL_OFFSET + 13] == b"spl-component"
    assert image.read_bytes()[UBOOT_OFFSET : UBOOT_OFFSET + 15] == b"uboot-component"
    assert image.read_bytes()[ENV_OFFSET : ENV_OFFSET + 13] == b"env-component"

    rtt = image.read_bytes()[RTT_OFFSET : RTT_OFFSET + RTT_SIZE]
    payload = k230_image._unpack_rtt_payload(rtt)
    assert payload[: len(b"opensbi-prefix")] == b"opensbi-prefix"
    assert payload[len(b"opensbi-prefix") : PAYLOAD_OFFSET] == bytes(
        PAYLOAD_OFFSET - len(b"opensbi-prefix")
    )
    assert payload.endswith(b"new-kernel")

    partition = image.read_bytes()[446:462]
    assert partition[4] == 0x83
    assert struct.unpack_from("<I", partition, 8)[0] == ROOTFS_OFFSET // 512
    assert struct.unpack_from("<I", partition, 12)[0] == 1
    assert image.read_bytes()[510:512] == b"\x55\xaa"


def test_sdcard_image_rejects_bad_component_checksum(tmp_path):
    task, _paths, components = _task(tmp_path)
    components["uboot"].write_bytes(components["uboot"].read_bytes() + b"bad")

    with pytest.raises(SmartBuildError, match="sha256 mismatch") as error:
        task.executor(task, io.StringIO())

    assert error.value.code == "SOURCE"


def test_sdcard_image_without_rootfs_is_supported(tmp_path):
    task, paths, _components = _task(tmp_path, rootfs=False)

    assert task.executor(task, io.StringIO()) == 0
    image = paths.images_dir / SDCARD_IMAGE_BASENAME
    assert image.stat().st_size == RTT_OFFSET + RTT_SIZE
    assert "rootfs=none" in (paths.images_dir / f"{SDCARD_IMAGE_BASENAME}.manifest.txt").read_text(
        encoding="utf-8"
    )


def test_k230_backend_rejects_external_firmware_paths(tmp_path):
    root, _components = _project(tmp_path)
    board = root / "boards" / MACHINE_NAME / "board.yaml"
    text = board.read_text(encoding="utf-8").replace(
        "path: firmware/uboot.bin", "path: ../outside.bin"
    )
    board.write_text(text, encoding="utf-8")

    with pytest.raises(SmartBuildError, match="stay inside the board or chip directory"):
        load_machine(root, MACHINE_NAME)
