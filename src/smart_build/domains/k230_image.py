"""K230 family SD-card image backend.

The backend owns the K230 boot format instead of delegating to a vendor SDK
checkout. A board declares the small set of verified boot components it owns;
smart-build combines those components with the built kernel and rootfs.
"""

import gzip
import hashlib
import math
import shutil
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

from ..errors import SmartBuildError
from ..machines import load_machine, resolve_owned_path
from ..paths import validate_safe_name
from ..engine.tasks import Task
from .sdcard import SDCARD_IMAGE_TASK_ID

# Backend protocol: no machine-wide config key is needed. Firmware components
# and all K230 offsets are board metadata, so non-K230 machines never load this
# module or expose a K230 menu.
CONFIG_KEYS = ()

K230_HEADER_SIZE = 528
K230_MAGIC = b"K230"
K230_ENCRYPTION_NONE = 0
UBOOT_HEADER_SIZE = 64
UBOOT_MAGIC = 0x27051956
UBOOT_ARCH_RISCV = 26
UBOOT_OS_OPENSBI = 27
UBOOT_TYPE_MULTI = 4
UBOOT_COMP_GZIP = 1
SECTOR_SIZE = 512
BOOT_FIRMWARE_COMPRESSION = "gzip"
FIRMWARE_COMPONENTS = ("boot_prefix", "spl", "uboot", "env", "opensbi")

LAYOUT_KEYS = (
    "toc_offset",
    "spl_offset",
    "uboot_env_offset",
    "uboot_env_size",
    "uboot_offset",
    "rtt_offset",
    "rtt_size",
    "rtt_boot",
    "rootfs_offset",
    "rootfs_partition_type",
)


@dataclass(frozen=True)
class FirmwareComponent:
    name: str
    path: Path
    sha256: str
    compression: str = "raw"
    size: int | None = None
    payload_offset: str | None = None


@dataclass(frozen=True)
class K230BoardImage:
    """Validated per-board image description from board.yaml sdcard_image."""

    image_name: str
    genimage_name: str
    firmware: dict[str, FirmwareComponent]
    opensbi_payload_offset: str
    layout: dict


def validate_board(board_path, section, machine_name, owner_dirs=None):
    """Backend protocol: validate the merged sdcard_image mapping."""
    _parse_section(board_path, section, machine_name, owner_dirs)


def image_basename(machine):
    """Backend protocol: primary artifact file name for the board."""
    return machine_image_config(machine).image_name


def create_task(paths, machine, rootfs_image=None, rootfs_task_ids=(), command_runner=None):
    """Backend protocol: build the real sdcard:image task."""
    board = machine_image_config(machine)
    image = paths.images_dir / board.image_name
    image_gz = paths.images_dir / f"{board.image_name}.gz"
    checksum = paths.images_dir / f"{board.image_name}.sha256"
    manifest_file = paths.images_dir / f"{board.image_name}.manifest.txt"
    kernel = paths.images_dir / "rtthread.bin"
    layout = board.layout
    manifest = {
        "image": str(image),
        "gzip": str(image_gz),
        "sha256_file": str(checksum),
        "manifest_file": str(manifest_file),
        "firmware": _firmware_manifest(board.firmware),
        "kernel": str(kernel),
        "rootfs_source": str(rootfs_image) if rootfs_image is not None else "none",
        "rtt_offset": layout["rtt_offset"],
        "rtt_size": layout["rtt_size"],
        "rootfs_offset": layout["rootfs_offset"] if rootfs_image is not None else "none",
        "opensbi_payload_offset": board.opensbi_payload_offset,
    }
    component_inputs = [component.path for component in board.firmware.values()]
    return Task(
        id=SDCARD_IMAGE_TASK_ID,
        domain="image",
        action="sdcard",
        inputs=[*component_inputs, kernel, *([rootfs_image] if rootfs_image is not None else [])],
        outputs=[image, image_gz, checksum, manifest_file],
        deps=("kernel:build", *rootfs_task_ids),
        workdir=paths.work_dir / "sdcard-image",
        env={"MACHINE": paths.machine},
        run_class="serial",
        cache_policy="never",
        log_path=paths.logs_dir / "sdcard-image.log",
        executor=_make_sdcard_image_executor(
            board=board,
            output_image=image,
            output_gzip=image_gz,
            output_checksum=checksum,
            output_manifest=manifest_file,
            kernel=kernel,
            rootfs_image=rootfs_image,
        ),
        cache_extra={"sdcard_image": manifest},
        manifest_fields={"sdcard_image": manifest},
    )


def doctor_checks(paths, machine):
    """Backend protocol: report the board-owned boot components."""
    from ..doctor import DoctorCheck

    board = machine_image_config(machine)
    status = "ready"
    for component in board.firmware.values():
        try:
            _verify_sha256(component.path, component.sha256)
        except SmartBuildError:
            status = "checksum-mismatch"
            break
    return [
        DoctorCheck(
            "k230-boot-firmware",
            f"{status}: {len(board.firmware)} board firmware components",
            str(next(iter(board.firmware.values())).path),
        )
    ]


def kconfig_fragment(machine):
    """Backend protocol: K230 uses declarative board metadata only."""
    return ""


def machine_image_config(machine):
    """Parse the merged (chip + board) sdcard_image section of a machine."""
    section = machine.sdcard_image
    board_path = machine.description_paths[0] if machine.description_paths else machine.name
    if not isinstance(section, dict):
        raise SmartBuildError(
            "CONFIG", f"{board_path}: sdcard_image must be a mapping for k230 boards"
        )
    return _parse_section(board_path, section, machine.name, machine.owner_dirs)


def board_image_config(root, machine_name):
    """Load and validate a machine's sdcard_image configuration."""
    return machine_image_config(load_machine(root, machine_name))


def _parse_section(board_path, section, machine_name, owner_dirs=None):
    owners = tuple(owner_dirs) if owner_dirs else (Path(board_path).parent,)
    firmware, opensbi_payload_offset = _parse_firmware(board_path, section.get("firmware"), owners)
    layout = _parse_layout(board_path, section.get("layout"))
    _validate_layout(board_path, layout, firmware, opensbi_payload_offset)
    image_name = _optional_safe_name(
        board_path, section, "image_name", f"{machine_name}-sdcard.img"
    )
    genimage_name = _optional_safe_name(
        board_path, section, "genimage_name", f"sysimage-{machine_name}.img"
    )
    return K230BoardImage(
        image_name=image_name,
        genimage_name=genimage_name,
        firmware=firmware,
        opensbi_payload_offset=opensbi_payload_offset,
        layout=layout,
    )


def _parse_firmware(board_path, raw, owner_dirs):
    if not isinstance(raw, dict):
        raise SmartBuildError(
            "CONFIG", f"{board_path}: sdcard_image.firmware must be a mapping"
        )
    unknown = sorted(set(raw) - set(FIRMWARE_COMPONENTS))
    if unknown:
        raise SmartBuildError(
            "CONFIG",
            f"{board_path}: unknown sdcard_image.firmware keys: {', '.join(unknown)}; "
            f"expected: {', '.join(FIRMWARE_COMPONENTS)}",
        )
    firmware = {}
    for name in FIRMWARE_COMPONENTS:
        component = raw.get(name)
        if not isinstance(component, dict):
            raise SmartBuildError(
                "CONFIG", f"{board_path}: sdcard_image.firmware.{name} must be a mapping"
            )
        relative_path = component.get("path")
        if not isinstance(relative_path, str) or not relative_path:
            raise SmartBuildError(
                "CONFIG", f"{board_path}: sdcard_image.firmware.{name}.path must be non-empty"
            )
        path = _board_file(board_path, relative_path, owner_dirs)
        sha256 = component.get("sha256")
        if not isinstance(sha256, str) or len(sha256) != 64 or any(
            char not in "0123456789abcdefABCDEF" for char in sha256
        ):
            raise SmartBuildError(
                "CONFIG", f"{board_path}: sdcard_image.firmware.{name}.sha256 must be 64 hex characters"
            )
        compression = component.get("compression", "raw")
        if compression not in ("raw", BOOT_FIRMWARE_COMPRESSION):
            raise SmartBuildError(
                "CONFIG",
                f"{board_path}: unsupported compression for firmware component {name}: {compression!r}",
            )
        size = component.get("size")
        parsed_size = None if size is None else _parse_size(
            board_path, f"sdcard_image.firmware.{name}.size", size
        )
        if name == "boot_prefix" and parsed_size is None:
            raise SmartBuildError(
                "CONFIG", f"{board_path}: sdcard_image.firmware.boot_prefix.size is required"
            )
        payload_offset = component.get("payload_offset")
        if name == "opensbi":
            payload_offset = _layout_value(
                board_path,
                "sdcard_image.firmware.opensbi.payload_offset",
                payload_offset,
            )
        elif payload_offset is not None:
            raise SmartBuildError(
                "CONFIG", f"{board_path}: only the opensbi component may set payload_offset"
            )
        firmware[name] = FirmwareComponent(
            name=name,
            path=path,
            sha256=sha256.lower(),
            compression=compression,
            size=parsed_size,
            payload_offset=payload_offset,
        )
    return firmware, firmware["opensbi"].payload_offset


def _board_file(board_path, relative_path, owner_dirs):
    # Firmware may live with the board or be shared by the chip directory.
    path = resolve_owned_path(owner_dirs, relative_path, f"{board_path}: firmware path")
    if not path.is_file():
        raise SmartBuildError("CONFIG", f"{board_path}: firmware file does not exist: {relative_path}")
    return path


def _optional_safe_name(board_path, section, key, default):
    value = section.get(key)
    if value is None:
        return default
    if not isinstance(value, str) or not value:
        raise SmartBuildError("CONFIG", f"{board_path}: sdcard_image.{key} must be non-empty")
    return validate_safe_name(value, f"sdcard_image.{key}")


def _parse_layout(board_path, raw_layout):
    if not isinstance(raw_layout, dict):
        raise SmartBuildError(
            "CONFIG", f"{board_path}: sdcard_image.layout must be a mapping"
        )
    unknown = sorted(set(raw_layout) - set(LAYOUT_KEYS))
    if unknown:
        raise SmartBuildError(
            "CONFIG",
            f"{board_path}: unknown sdcard_image.layout keys: {', '.join(unknown)}; "
            f"expected: {', '.join(LAYOUT_KEYS)}",
        )
    layout = {}
    for key in LAYOUT_KEYS:
        if key not in raw_layout:
            raise SmartBuildError(
                "CONFIG", f"{board_path}: sdcard_image.layout.{key} is required"
            )
        layout[key] = _layout_value(board_path, f"sdcard_image.layout.{key}", raw_layout[key])
    return layout


def _layout_value(board_path, key, value):
    if isinstance(value, bool):
        raise SmartBuildError("CONFIG", f"{board_path}: {key} must be an offset string")
    if isinstance(value, int):
        return f"0x{value:x}"
    if isinstance(value, str) and value.strip():
        return value.strip()
    raise SmartBuildError("CONFIG", f"{board_path}: {key} must be an offset string")


def _validate_layout(board_path, layout, firmware, opensbi_payload_offset):
    offsets = {key: _parse_size(board_path, key, value) for key, value in layout.items()}
    payload_offset = _parse_size(
        board_path,
        "sdcard_image.firmware.opensbi.payload_offset",
        opensbi_payload_offset,
    )
    if offsets["rtt_offset"] < offsets["spl_offset"]:
        raise SmartBuildError("CONFIG", f"{board_path}: rtt_offset must follow spl_offset")
    if offsets["rootfs_offset"] < offsets["rtt_offset"] + offsets["rtt_size"]:
        raise SmartBuildError(
            "CONFIG", f"{board_path}: rootfs_offset overlaps the K230 RT-Thread slot"
        )
    if offsets["rootfs_offset"] % SECTOR_SIZE:
        raise SmartBuildError("CONFIG", f"{board_path}: rootfs_offset must be sector-aligned")
    if firmware["boot_prefix"].size < offsets["rootfs_offset"]:
        raise SmartBuildError(
            "CONFIG", f"{board_path}: boot_prefix.size must cover the rootfs offset"
        )
    if payload_offset <= 0:
        raise SmartBuildError(
            "CONFIG", f"{board_path}: firmware.opensbi.payload_offset must be positive"
        )


def _parse_size(board_path, key, value):
    text = str(value).strip().lower()
    units = (("g", 1024**3), ("m", 1024**2), ("k", 1024), ("b", 1))
    for suffix, multiplier in units:
        if text.endswith(suffix):
            number = text[: -len(suffix)].strip()
            break
    else:
        number = text
        multiplier = 1
    try:
        if number.startswith("0x"):
            result = int(number, 16) * multiplier
        else:
            result = int(number) * multiplier
    except ValueError as exc:
        raise SmartBuildError("CONFIG", f"{board_path}: {key} is not a valid size: {value}") from exc
    if result < 0:
        raise SmartBuildError("CONFIG", f"{board_path}: {key} must not be negative")
    return result


def _make_sdcard_image_executor(
    board,
    output_image,
    output_gzip,
    output_checksum,
    output_manifest,
    kernel,
    rootfs_image,
):
    def executor(task, log):
        if not kernel.is_file():
            raise SmartBuildError("IMAGE", f"kernel artifact not found: {kernel}")
        if rootfs_image is not None and not rootfs_image.is_file():
            raise SmartBuildError("IMAGE", f"rootfs artifact not found: {rootfs_image}")

        _verify_firmware_components(board.firmware)
        layout = board.layout
        rtt_offset = _parse_size(task.workdir, "rtt_offset", layout["rtt_offset"])
        rtt_size = _parse_size(task.workdir, "rtt_size", layout["rtt_size"])
        rootfs_offset = _parse_size(task.workdir, "rootfs_offset", layout["rootfs_offset"])
        output_size = rootfs_offset + rootfs_image.stat().st_size if rootfs_image else rtt_offset + rtt_size
        output_size = _align(output_size, SECTOR_SIZE)

        _prepare_new_output(output_image)
        output_image.parent.mkdir(parents=True, exist_ok=True)
        with output_image.open("wb") as handle:
            handle.truncate(output_size)
        _copy_boot_prefix(
            board.firmware["boot_prefix"],
            output_image,
            rootfs_offset if rootfs_image else output_size,
        )
        _write_component_at(
            output_image,
            _parse_size(task.workdir, "spl_offset", layout["spl_offset"]),
            board.firmware["spl"],
            _parse_size(task.workdir, "uboot_env_offset", layout["uboot_env_offset"]),
        )
        _write_component_at(
            output_image,
            _parse_size(task.workdir, "uboot_env_offset", layout["uboot_env_offset"]),
            board.firmware["env"],
            _parse_size(task.workdir, "uboot_env_offset", layout["uboot_env_offset"])
            + _parse_size(task.workdir, "uboot_env_size", layout["uboot_env_size"]),
            fill_to_limit=True,
        )
        _write_component_at(
            output_image,
            _parse_size(task.workdir, "uboot_offset", layout["uboot_offset"]),
            board.firmware["uboot"],
            rtt_offset,
        )

        rtt_image = _build_rtt_image(
            opensbi=board.firmware["opensbi"],
            payload_offset=_parse_size(
                task.workdir,
                "opensbi_payload_offset",
                board.opensbi_payload_offset,
            ),
            kernel=kernel,
        )
        _write_range(output_image, rtt_offset, rtt_image, rtt_size)
        if rootfs_image is not None:
            _write_mbr(output_image, rootfs_offset, rootfs_image.stat().st_size, layout["rootfs_partition_type"])
            _write_file_at(output_image, rootfs_offset, rootfs_image)

        _publish_outputs(
            output_image,
            output_gzip,
            output_checksum,
            output_manifest,
            board,
            rootfs_image,
            rtt_image,
            log,
        )
        task.manifest_fields["sdcard_image"].update(
            {
                "size_bytes": output_image.stat().st_size,
                "sha256": _sha256_file(output_image),
                "rtt_image_size": len(rtt_image),
            }
        )
        log.write(f"wrote sdcard image: {output_image}\n")
        return 0

    return executor


def _verify_firmware_components(components):
    for component in components.values():
        _verify_sha256(component.path, component.sha256)


def _copy_boot_prefix(component, output, length):
    copied = 0
    if component.size is not None and component.size < length:
        raise SmartBuildError(
            "SOURCE", f"K230 boot prefix is shorter than required boot region: {component.path}"
        )
    try:
        if component.compression == BOOT_FIRMWARE_COMPRESSION:
            source_context = gzip.open(component.path, "rb")
        else:
            source_context = component.path.open("rb")
        with source_context as source, Path(output).open("r+b") as destination:
            destination.seek(0)
            while copied < length:
                chunk = source.read(min(1024 * 1024, length - copied))
                if not chunk:
                    break
                destination.write(chunk)
                copied += len(chunk)
    except (OSError, EOFError, gzip.BadGzipFile) as exc:
        raise SmartBuildError("SOURCE", f"failed to read K230 boot prefix {component.path}: {exc}") from exc
    if copied != length:
        raise SmartBuildError(
            "SOURCE", f"K230 boot prefix is shorter than required boot region: {component.path}"
        )


def _build_rtt_image(opensbi, payload_offset, kernel):
    prefix = _read_component(opensbi)
    if payload_offset < len(prefix):
        raise SmartBuildError(
            "IMAGE",
            f"K230 OpenSBI component is larger than its payload offset: {len(prefix)} > {payload_offset}",
        )
    payload = prefix + bytes(payload_offset - len(prefix)) + Path(kernel).read_bytes()
    compressed = bytearray(gzip.compress(payload, compresslevel=9, mtime=0))
    compressed[2] = 9  # K230 private gzip identifies its stream with method 9.
    multi_data = struct.pack(">II", len(compressed), 0) + compressed
    uboot = _uboot_image(multi_data, name="rtt", image_type=UBOOT_TYPE_MULTI, os_id=UBOOT_OS_OPENSBI)
    versioned = b"\0\0\0\0" + uboot
    digest = hashlib.sha256(versioned).digest()
    return K230_MAGIC + struct.pack("<II", len(versioned), K230_ENCRYPTION_NONE) + digest + bytes(484) + versioned


def _unpack_rtt_payload(firmware):
    firmware = bytes(firmware)
    if len(firmware) < K230_HEADER_SIZE or firmware[:4] != K230_MAGIC:
        raise SmartBuildError("IMAGE", "K230 RT-Thread image has an invalid header")
    length, encryption = struct.unpack_from("<II", firmware, 4)
    if encryption != K230_ENCRYPTION_NONE or length + K230_HEADER_SIZE > len(firmware):
        raise SmartBuildError("IMAGE", "K230 RT-Thread image is encrypted or truncated")
    versioned = firmware[K230_HEADER_SIZE : K230_HEADER_SIZE + length]
    if hashlib.sha256(versioned).digest() != firmware[12:44]:
        raise SmartBuildError("IMAGE", "K230 RT-Thread image checksum does not match its header")
    if len(versioned) < 4 + UBOOT_HEADER_SIZE:
        raise SmartBuildError("IMAGE", "K230 RT-Thread image is missing its U-Boot image")
    return _unpack_uboot_payload(versioned[4:])


def _unpack_uboot_payload(image):
    if len(image) < UBOOT_HEADER_SIZE or struct.unpack_from(">I", image, 0)[0] != UBOOT_MAGIC:
        raise SmartBuildError("IMAGE", "K230 RT-Thread image is missing a U-Boot image header")
    header = image[:UBOOT_HEADER_SIZE]
    header_crc = struct.unpack_from(">I", header, 4)[0]
    candidate = bytearray(header)
    struct.pack_into(">I", candidate, 4, 0)
    if zlib.crc32(candidate) & 0xFFFFFFFF != header_crc:
        raise SmartBuildError("IMAGE", "K230 RT-Thread image U-Boot header checksum is invalid")
    length = struct.unpack_from(">I", header, 12)[0]
    payload = image[UBOOT_HEADER_SIZE : UBOOT_HEADER_SIZE + length]
    if len(payload) != length or zlib.crc32(payload) & 0xFFFFFFFF != struct.unpack_from(">I", header, 24)[0]:
        raise SmartBuildError("IMAGE", "K230 RT-Thread image U-Boot payload checksum is invalid")
    if header[30] != UBOOT_TYPE_MULTI or header[31] != UBOOT_COMP_GZIP or len(payload) < 8:
        raise SmartBuildError("IMAGE", "K230 RT-Thread image is not a gzip multi-image")
    compressed_length = struct.unpack_from(">I", payload, 0)[0]
    compressed = bytearray(payload[8 : 8 + compressed_length])
    if len(compressed) != compressed_length or compressed[:3] != b"\x1f\x8b\x09":
        raise SmartBuildError("IMAGE", "K230 RT-Thread image has an invalid private gzip payload")
    compressed[2] = 8
    try:
        return gzip.decompress(compressed)
    except (OSError, EOFError, gzip.BadGzipFile) as exc:
        raise SmartBuildError("IMAGE", f"failed to decompress K230 RT-Thread image: {exc}") from exc


def _uboot_image(payload, name, image_type, os_id):
    header = bytearray(UBOOT_HEADER_SIZE)
    struct.pack_into(">I", header, 0, UBOOT_MAGIC)
    struct.pack_into(">I", header, 8, 0)
    struct.pack_into(">I", header, 12, len(payload))
    struct.pack_into(">I", header, 16, 0)
    struct.pack_into(">I", header, 20, 0)
    struct.pack_into(">I", header, 24, zlib.crc32(payload) & 0xFFFFFFFF)
    header[28:32] = bytes((os_id, UBOOT_ARCH_RISCV, image_type, UBOOT_COMP_GZIP))
    encoded_name = name.encode("ascii")
    if len(encoded_name) > 31:
        raise SmartBuildError("IMAGE", f"U-Boot image name is too long: {name}")
    header[32 : 32 + len(encoded_name)] = encoded_name
    struct.pack_into(">I", header, 4, zlib.crc32(header) & 0xFFFFFFFF)
    return bytes(header) + payload


def _write_mbr(image, rootfs_offset, rootfs_size, partition_type):
    if rootfs_offset % SECTOR_SIZE or rootfs_size <= 0:
        raise SmartBuildError("IMAGE", "K230 rootfs must have a positive sector-aligned layout")
    partition_id = _parse_partition_type(partition_type)
    sectors = math.ceil(rootfs_size / SECTOR_SIZE)
    start = rootfs_offset // SECTOR_SIZE
    if start > 0xFFFFFFFF or sectors > 0xFFFFFFFF:
        raise SmartBuildError("IMAGE", "K230 rootfs partition exceeds MBR limits")
    mbr = bytearray(512)
    with Path(image).open("rb") as source:
        mbr[:] = source.read(512)
    mbr[446:510] = bytes(64)
    struct.pack_into(
        "<B3sB3sII",
        mbr,
        446,
        0,
        b"\x00\x02\x00",
        partition_id,
        b"\xff\xff\xff",
        start,
        sectors,
    )
    mbr[510:512] = b"\x55\xaa"
    with Path(image).open("r+b") as destination:
        destination.seek(0)
        destination.write(mbr)


def _parse_partition_type(value):
    text = str(value).strip().lower()
    try:
        result = int(text, 16) if text.startswith("0x") else int(text)
    except ValueError as exc:
        raise SmartBuildError("CONFIG", f"invalid K230 rootfs partition type: {value}") from exc
    if not 0 <= result <= 0xFF:
        raise SmartBuildError("CONFIG", f"K230 rootfs partition type is out of range: {value}")
    return result


def _write_range(path, offset, data, limit):
    if len(data) > limit:
        raise SmartBuildError(
            "IMAGE", f"K230 RT-Thread image is too large: {len(data)} bytes > {limit} bytes"
        )
    with Path(path).open("r+b") as handle:
        handle.seek(offset)
        handle.write(data)
        remaining = limit - len(data)
        while remaining:
            chunk = min(remaining, 1024 * 1024)
            handle.write(bytes(chunk))
            remaining -= chunk


def _write_file_at(destination, offset, source):
    with Path(destination).open("r+b") as output, Path(source).open("rb") as input_file:
        output.seek(offset)
        shutil.copyfileobj(input_file, output, length=1024 * 1024)


def _read_component(component):
    try:
        if component.compression == BOOT_FIRMWARE_COMPRESSION:
            with gzip.open(component.path, "rb") as handle:
                data = handle.read()
        else:
            data = component.path.read_bytes()
    except (OSError, EOFError, gzip.BadGzipFile) as exc:
        raise SmartBuildError("SOURCE", f"failed to read firmware component {component.path}: {exc}") from exc
    if component.size is not None and len(data) != component.size:
        raise SmartBuildError(
            "SOURCE",
            f"firmware component {component.path} has size {len(data)}, expected {component.size}",
        )
    return data


def _write_component_at(destination, offset, component, limit, fill_to_limit=False):
    data = _read_component(component)
    if len(data) > limit - offset:
        raise SmartBuildError(
            "IMAGE", f"K230 firmware component {component.name} does not fit before offset 0x{limit:x}"
        )
    with Path(destination).open("r+b") as output:
        output.seek(offset)
        output.write(data)
        if fill_to_limit:
            remaining = limit - offset - len(data)
            while remaining:
                chunk = min(remaining, 1024 * 1024)
                output.write(bytes(chunk))
                remaining -= chunk


def _publish_outputs(
    output_image,
    output_gzip,
    output_checksum,
    output_manifest,
    board,
    rootfs_image,
    rtt_image,
    log,
):
    for path in (output_gzip, output_checksum, output_manifest):
        _prepare_new_output(path)
    _write_gzip(output_image, output_gzip)
    image_sha256 = _sha256_file(output_image)
    gzip_sha256 = _sha256_file(output_gzip)
    output_checksum.write_text(
        f"{image_sha256}  {output_image.name}\n{gzip_sha256}  {output_gzip.name}\n",
        encoding="utf-8",
    )
    layout = board.layout
    manifest_lines = [
        f"image={output_image}",
        f"size_bytes={output_image.stat().st_size}",
        f"gzip_size_bytes={output_gzip.stat().st_size}",
        "firmware_components=" + ",".join(
            f"{name}:{component.path}" for name, component in board.firmware.items()
        ),
        f"rtt_offset={layout['rtt_offset']}",
        f"rtt_size={layout['rtt_size']}",
        f"rtt_image_size={len(rtt_image)}",
    ]
    if rootfs_image is not None:
        manifest_lines.extend(
            [
                f"rootfs_offset={layout['rootfs_offset']}",
                f"rootfs_source={rootfs_image}",
            ]
        )
    else:
        manifest_lines.append("rootfs=none")
    manifest_lines.extend([f"sha256={image_sha256}", f"gzip_sha256={gzip_sha256}"])
    output_manifest.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    log.write(f"image size: {output_image.stat().st_size} bytes, gzip: {output_gzip.stat().st_size} bytes\n")


def _write_gzip(source, destination):
    with Path(source).open("rb") as raw, gzip.GzipFile(
        filename=str(destination), mode="wb", compresslevel=6, mtime=0
    ) as packed:
        shutil.copyfileobj(raw, packed)


def _verify_sha256(path, expected):
    actual = _sha256_file(path)
    if actual != expected:
        raise SmartBuildError(
            "SOURCE", f"K230 firmware component sha256 mismatch: {path} expected {expected} got {actual}"
        )


def _firmware_manifest(components):
    return {
        name: {
            "path": str(component.path),
            "sha256": component.sha256,
            "compression": component.compression,
            **({"size": component.size} if component.size is not None else {}),
        }
        for name, component in components.items()
    }


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _align(value, alignment):
    return ((value + alignment - 1) // alignment) * alignment


def _prepare_new_output(path):
    output = Path(path)
    if output.is_symlink():
        raise SmartBuildError("IMAGE", f"refusing to replace symlink output: {output}")
    if not output.exists():
        return
    if not output.is_file():
        raise SmartBuildError("IMAGE", f"refusing to replace non-file output: {output}")
    if output.stat().st_nlink > 1:
        raise SmartBuildError("IMAGE", f"refusing to replace hardlink output: {output}")
    output.unlink()
