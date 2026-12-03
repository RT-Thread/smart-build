import shutil
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..config import DEFAULT_ROOTFS_IMAGE_FORMAT, load_machine_config, load_workspace_config
from ..errors import SmartBuildError
from ..machines import DEFAULT_QEMU_ROLE, load_machine
from ..paths import board_defconfig_path
from ..engine.tasks import Task
from .devicetree import CUSTOM_DTB_NAME, DEVICETREE_TASK_ID, validate_dtb


QEMU_SCRIPT_TASK_ID = "qemu-script:generate"
QEMU_SCRIPT_NAME = "run_qemu_nographic.sh"
DEFAULT_ROOTFS_IMAGE = "minirootfs.img"
FULL_ROOTFS_IMAGE = "rootfs.img"
ALLOWED_ROOTFS_IMAGES = ("minirootfs.img", "busybox-rootfs.img", FULL_ROOTFS_IMAGE)
QEMU_SMOKE_LOG_NAME = "qemu-smoke.log"
QEMU_SMOKE_MARKERS = ("RT-Thread", "msh />")
QEMU_SMOKE_FAILURE_MARKERS = (
    "assertion failed",
    "rt_aspace_fault_try_fix",
    "User prefetch abort",
    "User data abort",
)
ROOTFS_DRIVER_BY_IMAGE_FORMAT = {
    "ext4": "ext",
    "fat": "elm",
}


@dataclass(frozen=True)
class QemuProfile:
    """Data record describing one QEMU machine family.

    Boards reference a profile with ``qemu.profile`` in board.yaml; boards
    sharing a profile need no code changes. A genuinely new QEMU machine
    family is one new entry in QEMU_PROFILES below.
    """

    name: str
    memory: str
    machine_flags: tuple = ()
    requires_cpu: bool = False
    smp: str | None = None
    bootargs: object = None  # callable(rootfs_format) -> str; None = no -append
    rootfs_attachment: str = "virtio-blk"  # "virtio-blk" | "sd"
    serial_mon_stdio: bool = False
    hostfwd_port: int | None = None
    net_device: str | None = None
    extra_devices: tuple = ()
    power_of_two: bool = False  # rootfs image must be padded to a power of two
    # CPU selection: default_cpu is used when the board sets no qemu.cpu;
    # cpu_options are appended to whichever CPU model is selected.
    default_cpu: str | None = None
    cpu_options: str | None = None
    extra_args: tuple = ()
    # virt machines generate a device tree and accept -dtb/-append overrides.
    devicetree: bool = False


QEMU_PROFILES = {
    profile.name: profile
    for profile in (
        QemuProfile(
            name="virt-aarch64",
            memory="256M",
            machine_flags=("acpi=on", "its=on", "gic-version=2"),
            requires_cpu=True,
            smp="1",
            bootargs=lambda fmt: (
                "console=ttyAMA0 earlycon cma=8M coherent_pool=2M "
                f"root=vda0 rootfstype={_rootfs_driver(fmt, 'virt-aarch64')} rootwait rw"
            ),
            serial_mon_stdio=True,
            hostfwd_port=58080,
            net_device="virtio-net-device,netdev=net0,speed=800000",
            extra_devices=("virtio-rng-device", "virtio-serial-device"),
            devicetree=True,
        ),
        QemuProfile(
            name="virt-riscv64",
            memory="256M",
            bootargs=lambda fmt: (
                "console=ttyS0 earlycon=sbi cma=8M coherent_pool=2M "
                f"root=vda0 rootfstype={_rootfs_driver(fmt, 'virt-riscv64')} rootwait rw"
            ),
            serial_mon_stdio=True,
            hostfwd_port=58081,
            net_device="virtio-net-device,netdev=net0",
            extra_devices=("virtio-serial-device",),
            default_cpu="rv64",
            cpu_options="sv48=off,sv57=off",
            extra_args=("-global", "virtio-mmio.force-legacy=false"),
            devicetree=True,
        ),
        QemuProfile(
            name="vexpress-a9",
            memory="128M",
            rootfs_attachment="sd",
            power_of_two=True,
        ),
    )
}


def get_qemu_profile(profile_name):
    profile = QEMU_PROFILES.get(profile_name or "")
    if profile is None:
        raise SmartBuildError("CONFIG", f"unsupported qemu profile {profile_name!r}")
    return profile


def qemu_support_problem(machine):
    """Return why QEMU targets are unavailable, or None when they are usable.

    A board is QEMU-capable only when it declares the full metadata triple and
    the named profile is actually implemented in QEMU_PROFILES. Declaring a
    profile without implementing it is a board metadata bug, but it must not
    break builds that do not ask for QEMU.
    """
    missing = [
        field
        for field in ("qemu_binary", "qemu_profile", "qemu_machine")
        if not getattr(machine, field, None)
    ]
    if missing:
        return "does not provide QEMU metadata"
    if getattr(machine, "qemu_profile", None) not in QEMU_PROFILES:
        return f"declares unimplemented QEMU profile {machine.qemu_profile!r}"
    return None


def machine_supports_qemu(machine):
    return qemu_support_problem(machine) is None


def machine_has_optional_qemu(machine):
    """True when QEMU support is an add-on for a physical board."""
    return getattr(machine, "qemu_role", DEFAULT_QEMU_ROLE) == "emulation"


def qemu_profile_has_devicetree(profile_name):
    profile = QEMU_PROFILES.get(profile_name or "")
    return bool(profile and profile.devicetree)


def qemu_profile_power_of_two(profile_name):
    profile = QEMU_PROFILES.get(profile_name or "")
    return bool(profile and profile.power_of_two)


def qemu_script_task(paths):
    script = paths.machine_dir / QEMU_SCRIPT_NAME
    machine = load_machine(paths.root, paths.machine)
    profile = get_qemu_profile(machine.qemu_profile)
    rootfs_format = _configured_rootfs_format(paths)
    command = qemu_command(machine, rootfs_format=rootfs_format)
    manifest = {
        "script": str(script),
        "command": command,
        "kernel": str(paths.images_dir / "rtthread.bin"),
        "profile": machine.qemu_profile,
        "binary": machine.qemu_binary,
        "machine": machine.qemu_machine,
        "cpu": machine.qemu_cpu,
        "rootfs_format": rootfs_format,
        "devicetree_mode": "custom" if machine.devicetree_source else "automatic",
        "dtb": str(paths.images_dir / CUSTOM_DTB_NAME) if machine.devicetree_source else None,
    }
    if "-append" in command:
        manifest["bootargs"] = command[command.index("-append") + 1]
    manifest.update(_rootfs_manifest(paths, machine))
    return Task(
        id=QEMU_SCRIPT_TASK_ID,
        domain="qemu",
        action="script",
        inputs=[],
        outputs=[script],
        deps=["kernel:build", *([DEVICETREE_TASK_ID] if machine.devicetree_source else [])],
        workdir=paths.work_dir / "qemu-script",
        env={"MACHINE": paths.machine},
        run_class="serial",
        cache_policy="never",
        log_path=paths.logs_dir / "qemu-script.log",
        executor=_make_qemu_script_executor(script, command, machine),
        cache_extra={"qemu": manifest},
        manifest_fields={"qemu": manifest},
    )


def qemu_command(machine, rootfs_format=DEFAULT_ROOTFS_IMAGE_FORMAT, dtb=None, bootargs=None):
    if dtb is None and getattr(machine, "devicetree_source", None) is not None:
        dtb = f"images/{CUSTOM_DTB_NAME}"
    profile = get_qemu_profile(machine.qemu_profile)
    tree_requested = (
        dtb is not None
        or bootargs is not None
        or getattr(machine, "devicetree_source", None) is not None
        or getattr(machine, "qemu_bootargs", None) is not None
    )
    if tree_requested and not profile.devicetree:
        raise SmartBuildError("CONFIG", "device tree and bootargs overrides require a QEMU virt profile")
    machine_arg = machine.qemu_machine
    if profile.machine_flags:
        machine_arg = f"{machine_arg},{','.join(profile.machine_flags)}"
    command = [machine.qemu_binary, "-M", machine_arg]
    cpu = machine.qemu_cpu or profile.default_cpu
    if profile.requires_cpu and not cpu:
        raise SmartBuildError(
            "CONFIG", f"qemu profile {profile.name!r} requires qemu.cpu"
        )
    if cpu:
        command += ["-cpu", f"{cpu},{profile.cpu_options}" if profile.cpu_options else cpu]
    if profile.smp:
        command += ["-smp", profile.smp]
    command += ["-m", profile.memory, "-kernel", "images/rtthread.bin"]
    if profile.devicetree:
        command += _virt_tree_args(machine, rootfs_format, dtb, bootargs, profile)
    elif profile.bootargs is not None:
        command += ["-append", profile.bootargs(rootfs_format)]
    command += ["-nographic"]
    if profile.serial_mon_stdio:
        command += ["-serial", "mon:stdio"]
    command += list(profile.extra_args)
    if profile.rootfs_attachment == "virtio-blk":
        command += [
            "-drive",
            "if=none,file=images/${ROOTFS_IMAGE},format=raw,id=blk0",
            "-device",
            "virtio-blk-device,drive=blk0",
        ]
    elif profile.rootfs_attachment == "sd":
        command += ["-sd", "images/${ROOTFS_IMAGE}"]
    else:
        raise SmartBuildError(
            "CONFIG",
            f"qemu profile {profile.name!r} has unsupported rootfs attachment "
            f"{profile.rootfs_attachment!r}",
        )
    if profile.hostfwd_port is not None:
        command += ["-netdev", f"user,id=net0,hostfwd=tcp::{profile.hostfwd_port}-:22"]
    if profile.net_device:
        command += ["-device", profile.net_device]
    for device in profile.extra_devices:
        command += ["-device", device]
    return command


def _virt_tree_args(machine, rootfs_format, dtb, bootargs, profile):
    if bootargs is None:
        bootargs = getattr(machine, "qemu_bootargs", None)
    if bootargs is None and profile.bootargs is not None:
        bootargs = profile.bootargs(rootfs_format)
    if not isinstance(bootargs, str) or "\0" in bootargs:
        raise SmartBuildError("CONFIG", "QEMU bootargs must be a string without NUL bytes")
    return ["-append", bootargs, *(["-dtb", str(dtb)] if dtb is not None and dtb is not False else [])]


def run_qemu_smoke(
    paths, timeout_seconds=30, rootfs_image=None, env=None, dtb=None, auto_dtb=False, bootargs=None,
):
    machine = load_machine(paths.root, paths.machine)
    if dtb is not None and auto_dtb:
        raise SmartBuildError("CONFIG", "--dtb and --auto-dtb are mutually exclusive")
    if (dtb is not None or auto_dtb or bootargs is not None) and not qemu_profile_has_devicetree(machine.qemu_profile):
        raise SmartBuildError("CONFIG", "device tree and bootargs overrides require a QEMU virt profile")
    tree = validate_dtb(dtb) if dtb is not None else None
    launcher = paths.machine_dir / QEMU_SCRIPT_NAME
    log_path = paths.logs_dir / QEMU_SMOKE_LOG_NAME
    if not launcher.is_file():
        raise SmartBuildError("DEPLOY", f"missing qemu launcher: {launcher}")
    rootfs_argument, cleanup_paths = _qemu_smoke_rootfs_argument(paths, machine, rootfs_image)

    command = [str(launcher), *rootfs_argument]
    if tree is not None:
        command.extend(["--dtb", str(tree)])
    elif auto_dtb:
        command.append("--auto-dtb")
    if bootargs is not None:
        if not isinstance(bootargs, str) or "\0" in bootargs:
            for path in cleanup_paths:
                path.unlink(missing_ok=True)
            raise SmartBuildError("CONFIG", "QEMU bootargs must be a string without NUL bytes")
        command.extend(["--append", bootargs])
    paths.logs_dir.mkdir(parents=True, exist_ok=True)
    try:
        try:
            result = subprocess.run(
                command,
                cwd=paths.machine_dir,
                check=False,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=timeout_seconds,
            )
            output = result.stdout or ""
            status = f"exit {result.returncode}"
        except subprocess.TimeoutExpired as exc:
            output = _timeout_output(exc)
            status = f"timeout after {timeout_seconds:g}s"
        except OSError as exc:
            raise SmartBuildError(
                "DEPLOY", f"failed to run qemu launcher {launcher}: {exc}; log={log_path}"
            ) from exc
    finally:
        for path in cleanup_paths:
            path.unlink(missing_ok=True)

    log_path.write_text(output, encoding="utf-8")
    failure_marker = _qemu_smoke_failure_marker(output)
    if failure_marker:
        raise SmartBuildError(
            "DEPLOY",
            f"qemu smoke failed ({status}); failure marker {failure_marker!r} found; log={log_path}",
        )
    if _has_qemu_smoke_marker(output):
        return log_path
    raise SmartBuildError(
        "DEPLOY",
        f"qemu smoke failed ({status}); boot marker not found; log={log_path}",
    )


def _rootfs_manifest(paths, machine):
    profile = get_qemu_profile(machine.qemu_profile)
    choices = ", ".join(ALLOWED_ROOTFS_IMAGES[:-1]) + f", or {ALLOWED_ROOTFS_IMAGES[-1]}"
    policy = (
        "sd-image-argument"
        if profile.rootfs_attachment == "sd"
        else "virtio-image-argument"
    )
    return {
        "rootfs_policy": policy,
        "default_image": _configured_rootfs_image(paths),
        "allowed_images": list(ALLOWED_ROOTFS_IMAGES),
        "image_argument": f"optional rootfs image name: {choices}",
    }


def _qemu_smoke_rootfs_argument(paths, machine, rootfs_image):
    get_qemu_profile(machine.qemu_profile)
    image_name = rootfs_image or _configured_rootfs_image(paths)
    if image_name not in ALLOWED_ROOTFS_IMAGES:
        choices = ", ".join(ALLOWED_ROOTFS_IMAGES)
        raise SmartBuildError(
            "DEPLOY", f"unsupported rootfs image {image_name!r}; expected one of: {choices}"
        )
    image = paths.images_dir / image_name
    if not image.is_file():
        raise SmartBuildError("DEPLOY", f"missing rootfs image: {image}")
    smoke_image_name = _prepare_qemu_smoke_rootfs_copy(paths, image, image_name)
    return [smoke_image_name], [paths.images_dir / smoke_image_name]


def _prepare_qemu_smoke_rootfs_copy(paths, image, image_name):
    smoke_image = paths.images_dir / f"qemu-smoke-{image_name}"
    shutil.copy2(image, smoke_image)
    return smoke_image.name


def _configured_rootfs_image(paths):
    values = _configured_build_values(paths)
    rootfs = values.get("ROOTFS")
    if rootfs == "basic":
        return "busybox-rootfs.img"
    if rootfs == "full":
        return FULL_ROOTFS_IMAGE
    return DEFAULT_ROOTFS_IMAGE


def _configured_rootfs_format(paths):
    values = _configured_build_values(paths)
    return values.get("ROOTFS_IMAGE_FORMAT", DEFAULT_ROOTFS_IMAGE_FORMAT)


def _configured_build_values(paths):
    defconfig = board_defconfig_path(paths.root, paths.machine)
    if defconfig.exists():
        return load_machine_config(paths.root, paths.machine)
    values = {}
    workspace_values = load_workspace_config(paths.root)
    if workspace_values.get("MACHINE") == paths.machine:
        values.update(workspace_values)
    return values


def _rootfs_driver(rootfs_format, profile):
    filesystem = ROOTFS_DRIVER_BY_IMAGE_FORMAT.get(rootfs_format)
    if filesystem is None:
        raise SmartBuildError(
            "CONFIG",
            f"qemu profile {profile!r} does not support rootfs image format {rootfs_format!r}",
        )
    return filesystem


def _timeout_output(exc):
    output = exc.output if exc.output is not None else exc.stdout
    if output is None:
        return ""
    if isinstance(output, bytes):
        return output.decode("utf-8", errors="replace")
    return output


def _has_qemu_smoke_marker(output):
    return any(marker in output for marker in QEMU_SMOKE_MARKERS)


def _qemu_smoke_failure_marker(output):
    return next((marker for marker in QEMU_SMOKE_FAILURE_MARKERS if marker in output), None)


def _make_qemu_script_executor(script, command, machine):
    def executor(task, log):
        _write_qemu_script(
            script,
            command,
            machine,
            task.manifest_fields["qemu"].get("default_image", DEFAULT_ROOTFS_IMAGE),
        )
        task.manifest_fields["qemu"]["script"] = str(script)
        task.manifest_fields["qemu"]["command"] = command
        log.write(f"wrote qemu launcher: {script}\n")
        return 0

    return executor


def _write_qemu_script(script, command, machine, default_image=DEFAULT_ROOTFS_IMAGE):
    path = Path(script)
    if path.is_symlink():
        raise SmartBuildError("DEPLOY", f"refusing to replace symlink output: {path}")
    if path.exists() and not path.is_file():
        raise SmartBuildError("DEPLOY", f"refusing to replace non-file output: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_script_text(command, machine, default_image), encoding="utf-8")
    path.chmod(0o755)


def _script_text(command, machine, default_image=DEFAULT_ROOTFS_IMAGE):
    get_qemu_profile(machine.qemu_profile)
    return _virt_script_text(command, default_image, machine)


def _virt_script_text(command, default_image, machine):
    supports_tree = qemu_profile_has_devicetree(machine.qemu_profile)
    tree_usage = " [--dtb FILE|--auto-dtb] [--append TEXT]" if supports_tree else ""
    default_dtb = '"${SCRIPT_DIR}/images/devicetree.dtb"' if getattr(machine, "devicetree_source", None) else "''"
    bootargs = command[command.index("-append") + 1] if supports_tree else ""
    return (
        f"{_script_header()}"
        'usage() {\n'
        f'    echo "usage: $(basename "$0") [minirootfs.img|busybox-rootfs.img|rootfs.img]{tree_usage}" >&2\n'
        "}\n"
        f"DTB={default_dtb}\n"
        f"BOOTARGS={shlex.quote(bootargs)}\n"
        f"{_rootfs_argument_text(default_image, supports_tree)}"
        f"{_kernel_check_text()}"
        'if [ ! -f "${ROOTFS}" ]; then\n'
        '    echo "missing rootfs image: ${ROOTFS}" >&2\n'
        "    exit 1\n"
        "fi\n"
        "\n"
        'if [ -n "${DTB}" ] && [ ! -f "${DTB}" ]; then\n'
        '    echo "missing device tree: ${DTB}" >&2\n'
        '    exit 1\n'
        'fi\n'
        f"{_qemu_command_text(command, supports_tree)}\n"
    )


def _kernel_only_script_text(command):
    return (
        f"{_script_header()}"
        'usage() {\n'
        '    echo "usage: $(basename "$0")" >&2\n'
        "}\n"
        'if [ "$#" -ne 0 ]; then\n'
        "    usage\n"
        "    exit 2\n"
        "fi\n"
        f"{_kernel_check_text()}"
        "\n"
        f"{_qemu_command_text(command)}\n"
    )


def _script_header():
    return (
        "#!/usr/bin/env bash\n"
        "set -e\n"
        'SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"\n'
    )


def _rootfs_argument_text(default_image=DEFAULT_ROOTFS_IMAGE, supports_tree=False):
    tree_options = (
        '        --dtb|--auto-dtb)\n'
        '            if [ "${DTB_SET}" -ne 0 ]; then usage; exit 2; fi\n'
        '            DTB_SET=1\n'
        '            if [ "$1" = "--auto-dtb" ]; then\n'
        '                DTB=""; shift\n'
        '            else\n'
        '                if [ "$#" -lt 2 ] || [ -z "$2" ]; then usage; exit 2; fi\n'
        '                DTB="$2"; shift 2\n'
        '            fi\n'
        '            ;;\n'
        '        --append)\n'
        '            if [ "$#" -lt 2 ]; then usage; exit 2; fi\n'
        '            BOOTARGS="$2"; shift 2\n'
        '            ;;\n'
    ) if supports_tree else ""
    return (
        f'ROOTFS_IMAGE="{default_image}"\n'
        'ROOTFS_SET=0\n'
        'DTB_SET=0\n'
        'while [ "$#" -gt 0 ]; do\n'
        '    case "$1" in\n'
        f'{tree_options}'
        '        --help|-h) usage; exit 0 ;;\n'
        '        -*) usage; exit 2 ;;\n'
        '        *)\n'
        '            if [ "${ROOTFS_SET}" -ne 0 ]; then usage; exit 2; fi\n'
        '            ROOTFS_SET=1; ROOTFS_IMAGE="$1"; shift\n'
        '            ;;\n'
        '    esac\n'
        'done\n'
        'case "${ROOTFS_IMAGE}" in\n'
        "    minirootfs.img|busybox-rootfs.img|rootfs.img|qemu-smoke-minirootfs.img|qemu-smoke-busybox-rootfs.img|qemu-smoke-rootfs.img) ;;\n"
        "    *)\n"
        "        usage\n"
        "        exit 2\n"
        "        ;;\n"
        "esac\n"
        'ROOTFS="${SCRIPT_DIR}/images/${ROOTFS_IMAGE}"\n'
        "\n"
    )


def _kernel_check_text():
    return (
        'KERNEL="${SCRIPT_DIR}/images/rtthread.bin"\n'
        "\n"
        'if [ ! -f "${KERNEL}" ]; then\n'
        '    echo "missing kernel image: ${KERNEL}" >&2\n'
        "    exit 1\n"
        "fi\n"
    )


def _qemu_command_text(command, supports_tree=False):
    parts = []
    index = 0
    while index < len(command):
        part = command[index]
        if supports_tree and part == "-dtb":
            index += 2
            continue
        if supports_tree and index > 0 and command[index - 1] == "-append":
            parts.append('"${BOOTARGS}"')
        else:
            parts.append(_script_command_part(part))
        index += 1
    lines = ["cmd=("]
    lines.extend(f"  {part}" for part in parts)
    lines.append(")")
    if supports_tree:
        lines.extend(['if [ -n "${DTB}" ]; then', '  cmd+=(-dtb "${DTB}")', 'fi'])
    lines.append('exec "${cmd[@]}"')
    return "\n".join(lines)


def _script_command_part(part):
    if part == "images/rtthread.bin":
        return '"${KERNEL}"'
    if part == "images/${ROOTFS_IMAGE}":
        return '"${ROOTFS}"'
    if part == "if=none,file=images/${ROOTFS_IMAGE},format=raw,id=blk0":
        return '"if=none,file=${ROOTFS},format=raw,id=blk0"'
    return shlex.quote(part)
