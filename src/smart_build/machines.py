from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse
import re

from .descriptions import load_description
from .errors import SmartBuildError
from .paths import (
    board_description_path,
    board_dir,
    canonical_machine_name,
    chip_description_path,
    chip_dir,
    toolchain_description_path,
    validate_safe_name,
)


SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

# QEMU roles: "native" boards are emulated because they have no physical
# target (vexpress/virt). "emulation" marks a physical board whose SoC
# happens to have a QEMU model; that support is optional and must never be
# required by the main build.
QEMU_ROLES = ("native", "emulation")
DEFAULT_QEMU_ROLE = "native"


@dataclass(frozen=True)
class ToolchainRelease:
    version: str
    package: str
    gcc_version: str | None = None
    url: str | None = None
    archive: str | None = None
    sha256: str | None = None
    strip_root: bool = True

    @property
    def downloadable(self):
        return self.url is not None


@dataclass(frozen=True)
class Machine:
    name: str
    arch: str
    bsp: str
    kernel_defconfig: Path
    toolchain_package: str
    target_triple: str
    prefix: str
    loader: str | None
    qemu_binary: str | None
    qemu_profile: str | None
    qemu_machine: str | None
    qemu_cpu: str | None
    root: Path = Path(".")
    title: str | None = None
    toolchain_version: str = ""
    toolchain_releases: tuple[ToolchainRelease, ...] = ()
    devicetree_source: Path | None = None
    devicetree_include_dirs: tuple[Path, ...] = ()
    qemu_bootargs: str | None = None
    qemu_role: str = DEFAULT_QEMU_ROLE
    sdcard_image_type: str | None = None
    # Chip layer: the board inherits chip.yaml fields and overlays the chip
    # directory. owner_dirs is the lookup order for board-relative files.
    chip: str | None = None
    owner_dirs: tuple[Path, ...] = ()
    description_paths: tuple[Path, ...] = ()
    sdcard_image: dict | None = None

    def kernel_overlay_dirs(self):
        """Kernel overlays applied in order: chip first, then board."""
        return tuple(directory / "kernel-overlay" for directory in reversed(self.owner_dirs))


def list_machines(root):
    """Load every board declared under <root>/boards (directories with board.yaml)."""
    boards_root = Path(root) / "boards"
    if not boards_root.is_dir():
        return []
    machines = []
    for child in sorted(boards_root.iterdir()):
        if child.is_dir() and (child / "board.yaml").is_file():
            machines.append(load_machine(root, child.name))
    return machines


def load_machine(root, machine):
    root_path = Path(root)
    machine_name = canonical_machine_name(_non_empty_string("machine", machine))
    owner_dir = board_dir(root_path, machine_name)
    board_path = board_description_path(root_path, machine_name)
    if not board_path.exists():
        raise SmartBuildError("CONFIG", f"unknown machine {machine_name!r}: {board_path} not found")

    description = load_description(board_path)
    if description.kind != "board":
        raise SmartBuildError("CONFIG", f"{board_path}: expected kind 'board', got {description.kind!r}")
    if description.name != machine_name:
        raise SmartBuildError(
            "CONFIG",
            f"{board_path}: board name {description.name!r} does not match machine {machine_name!r}",
        )

    data, chip_name, owner_dirs, description_paths = _inherit_chip(
        root_path, board_path, owner_dir, description.data
    )
    toolchain, toolchain_path = _toolchain_mapping(root_path, board_path, data)
    if toolchain_path is not None:
        description_paths = (*description_paths, toolchain_path)
    qemu = data.get("qemu", {})
    if qemu is None:
        qemu = {}
    if not isinstance(qemu, dict):
        raise SmartBuildError("CONFIG", f"{board_path}: qemu must be a mapping when set")
    qemu_role = DEFAULT_QEMU_ROLE
    if qemu:
        for field in ("qemu.binary", "qemu.profile", "qemu.machine"):
            _required_string(board_path, qemu, field)
        qemu_role = _optional_string(board_path, qemu, "qemu.role") or DEFAULT_QEMU_ROLE
        if qemu_role not in QEMU_ROLES:
            raise SmartBuildError(
                "CONFIG",
                f"{board_path}: qemu.role must be one of {', '.join(QEMU_ROLES)}; "
                f"got {qemu_role!r}",
            )
    tree_source, tree_includes = _devicetree_paths(owner_dirs, board_path, data)
    sdcard_image = data.get("sdcard_image", {})
    if sdcard_image is None:
        sdcard_image = {}
    if not isinstance(sdcard_image, dict):
        raise SmartBuildError("CONFIG", f"{board_path}: sdcard_image must be a mapping when set")
    sdcard_image_type = None
    if sdcard_image:
        sdcard_image_type = _required_string(board_path, sdcard_image, "sdcard_image.type")
        # The type selects an in-tree image backend (domains/sdcard.py); the
        # backend validates everything else in the section. Lazy import: the
        # backend modules depend on tasks.py, which imports this module.
        from .domains.sdcard import get_sdcard_backend

        get_sdcard_backend(sdcard_image_type).validate_board(
            board_path, sdcard_image, machine_name, owner_dirs
        )
    loader = _optional_string(board_path, toolchain, "toolchain.loader")
    package = validate_safe_name(
        _required_string(board_path, toolchain, "toolchain.package"),
        "toolchain package",
    )
    releases = _toolchain_releases(board_path, toolchain, package)
    default_version = _optional_string(board_path, toolchain, "toolchain.version")
    if releases:
        if default_version is None:
            default_version = releases[0].version
        if not any(release.version == default_version for release in releases):
            raise SmartBuildError(
                "CONFIG",
                f"{board_path}: toolchain.version {default_version!r} is not declared in toolchain.versions",
            )
        default_release = next(release for release in releases if release.version == default_version)
        if default_release.package != package:
            raise SmartBuildError(
                "CONFIG",
                f"{board_path}: default toolchain package {package!r} does not match "
                f"toolchain.versions entry {default_release.package!r}",
            )
    else:
        default_version = default_version or ""
        releases = (ToolchainRelease(version=default_version, package=package),)

    return Machine(
        root=root_path,
        name=machine_name,
        arch=_required_string(board_path, data, "arch"),
        bsp=_required_string(board_path, data, "bsp"),
        kernel_defconfig=_kernel_defconfig_path(owner_dirs, board_path, data),
        toolchain_package=package,
        target_triple=_required_string(board_path, toolchain, "toolchain.target"),
        prefix=_required_string(board_path, toolchain, "toolchain.prefix"),
        loader=loader,
        title=_optional_string(board_path, data, "title"),
        toolchain_version=default_version,
        toolchain_releases=releases,
        qemu_binary=_optional_string(board_path, qemu, "qemu.binary"),
        qemu_profile=_optional_string(board_path, qemu, "qemu.profile"),
        qemu_machine=_optional_string(board_path, qemu, "qemu.machine"),
        qemu_cpu=_optional_string(board_path, qemu, "qemu.cpu"),
        qemu_bootargs=_optional_string(board_path, qemu, "qemu.bootargs"),
        qemu_role=qemu_role,
        devicetree_source=tree_source,
        devicetree_include_dirs=tree_includes,
        sdcard_image_type=sdcard_image_type,
        chip=chip_name,
        owner_dirs=owner_dirs,
        description_paths=description_paths,
        sdcard_image=sdcard_image or None,
    )


def _toolchain_mapping(root, board_path, data):
    """Return the toolchain mapping, resolving a catalog reference.

    ``toolchain`` is either an inline mapping or the name of a shared
    ``toolchains/<name>.yaml`` description, so boards and chips of the same
    architecture never copy toolchain releases.
    """
    value = data.get("toolchain")
    if isinstance(value, dict):
        return value, None
    if not isinstance(value, str) or not value:
        raise SmartBuildError("CONFIG", f"{board_path}: toolchain must be a mapping or a toolchain name")
    path = toolchain_description_path(root, value)
    if not path.is_file():
        raise SmartBuildError("CONFIG", f"{board_path}: unknown toolchain {value!r}: {path} not found")
    description = load_description(path)
    if description.kind != "toolchain" or description.name != value:
        raise SmartBuildError("CONFIG", f"{path}: expected kind 'toolchain' named {value!r}")
    mapping = description.data.get("toolchain")
    if not isinstance(mapping, dict):
        raise SmartBuildError("CONFIG", f"{path}: toolchain must be a mapping")
    return mapping, path


# Identity fields belong to each description; everything else in chip.yaml is
# a default the board may override.
_IDENTITY_FIELDS = frozenset(("schema_version", "kind", "name", "title", "version", "chip"))


def _inherit_chip(root, board_path, board_owner, data):
    chip_name = data.get("chip")
    if chip_name is None:
        return data, None, (board_owner,), (board_path,)
    chip_name = validate_safe_name(_non_empty_string(f"{board_path}: chip", chip_name), "chip")
    chip_path = chip_description_path(root, chip_name)
    if not chip_path.is_file():
        raise SmartBuildError("CONFIG", f"{board_path}: unknown chip {chip_name!r}: {chip_path} not found")
    chip = load_description(chip_path)
    if chip.kind != "chip" or chip.name != chip_name:
        raise SmartBuildError(
            "CONFIG", f"{chip_path}: expected kind 'chip' named {chip_name!r}"
        )
    defaults = {key: value for key, value in chip.data.items() if key not in _IDENTITY_FIELDS}
    merged = _deep_merge(defaults, data)
    return merged, chip_name, (board_owner, chip_dir(root, chip_name)), (board_path, chip_path)


def _deep_merge(base, override):
    """Merge mappings recursively; override wins, lists are replaced."""
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def resolve_owned_path(owner_dirs, value, label):
    """Resolve a description-relative path: the board directory overlays the chip.

    The first owner directory containing the path wins; when none does, the
    board-relative candidate is returned so callers report a precise error.
    """
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts:
        raise SmartBuildError("CONFIG", f"{label} must stay inside the board or chip directory: {value}")
    candidates = []
    for owner in owner_dirs:
        owner_resolved = Path(owner).resolve()
        resolved = (owner_resolved / relative).resolve()
        if not resolved.is_relative_to(owner_resolved):
            raise SmartBuildError("CONFIG", f"{label} must stay under {owner}: {value}")
        if resolved.exists():
            return resolved
        candidates.append(resolved)
    return candidates[0]


def _devicetree_paths(owner_dirs, board_path, data):
    tree = data.get("devicetree")
    if tree is None:
        return None, ()
    if not isinstance(tree, dict):
        raise SmartBuildError("CONFIG", f"{board_path}: devicetree must be a mapping")
    source = _board_tree_path(
        owner_dirs, _required_string(board_path, tree, "devicetree.source"), "source"
    )
    if source.suffix not in {".dts", ".dtb"} or not source.is_file():
        raise SmartBuildError("CONFIG", f"devicetree.source must be an existing .dts or .dtb: {source}")
    includes = tree.get("include_dirs", [])
    if not isinstance(includes, list):
        raise SmartBuildError("CONFIG", f"{board_path}: devicetree.include_dirs must be a list")
    directories = tuple(_board_tree_path(owner_dirs, value, "include directory") for value in includes)
    for directory in directories:
        if not directory.is_dir():
            raise SmartBuildError("CONFIG", f"device tree include directory not found: {directory}")
    return source, directories


def _board_tree_path(owner_dirs, value, label):
    if not isinstance(value, str) or not value.strip():
        raise SmartBuildError("CONFIG", f"device tree {label} must be a non-empty path")
    return resolve_owned_path(owner_dirs, value, f"device tree {label}")


def _non_empty_string(field, value):
    if not isinstance(value, str) or not value:
        raise SmartBuildError("CONFIG", f"{field} must be a non-empty string")
    return value


def _required_string(path, data, field):
    key = field.rsplit(".", 1)[-1]
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise SmartBuildError("CONFIG", f"{path}: {field} must be a non-empty string")
    return value


def _kernel_defconfig_path(owner_dirs, board_path, data):
    value = _required_string(board_path, data, "kernel_defconfig")
    return resolve_owned_path(owner_dirs, value, f"{board_path}: kernel_defconfig")


def _optional_string(path, data, field):
    key = field.rsplit(".", 1)[-1]
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, str) and value.lower() == "none":
        return None
    if not isinstance(value, str):
        raise SmartBuildError("CONFIG", f"{path}: {field} must be a string when set")
    return value or None


def _toolchain_releases(board_path, toolchain, default_package):
    raw_releases = toolchain.get("versions")
    if raw_releases is None:
        return ()
    if not isinstance(raw_releases, list) or not raw_releases:
        raise SmartBuildError("CONFIG", f"{board_path}: toolchain.versions must be a non-empty list")

    releases = []
    versions = set()
    for index, raw_release in enumerate(raw_releases):
        label = f"toolchain.versions[{index}]"
        if not isinstance(raw_release, dict):
            raise SmartBuildError("CONFIG", f"{board_path}: {label} must be a mapping")
        version = validate_safe_name(
            _required_string(board_path, raw_release, f"{label}.version"),
            "toolchain version",
        )
        package = validate_safe_name(
            raw_release.get("package", default_package),
            "toolchain package",
        )
        if version in versions:
            raise SmartBuildError("CONFIG", f"{board_path}: duplicate toolchain version {version!r}")
        versions.add(version)
        releases.append(_toolchain_release(board_path, label, raw_release, version, package))
    return tuple(releases)


def _toolchain_release(board_path, label, data, version, package):
    gcc_version = _optional_string(board_path, data, f"{label}.gcc_version")
    source = data.get("source")
    if source is None:
        return ToolchainRelease(version=version, package=package, gcc_version=gcc_version)
    if not isinstance(source, dict):
        raise SmartBuildError("CONFIG", f"{board_path}: {label}.source must be a mapping")
    url = _required_string(board_path, source, f"{label}.source.url")
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise SmartBuildError("CONFIG", f"{board_path}: {label}.source.url must use HTTPS")
    archive = validate_safe_name(
        _required_string(board_path, source, f"{label}.source.archive"),
        "toolchain archive",
    )
    sha256 = _required_string(board_path, source, f"{label}.source.sha256")
    if not SHA256_RE.fullmatch(sha256):
        raise SmartBuildError(
            "CONFIG",
            f"{board_path}: {label}.source.sha256 must be 64 hex characters",
        )
    strip_root = source.get("strip_root", True)
    if not isinstance(strip_root, bool):
        raise SmartBuildError("CONFIG", f"{board_path}: {label}.source.strip_root must be a boolean")
    return ToolchainRelease(
        version=version,
        package=package,
        gcc_version=gcc_version,
        url=url,
        archive=archive,
        sha256=sha256.lower(),
        strip_root=strip_root,
    )
