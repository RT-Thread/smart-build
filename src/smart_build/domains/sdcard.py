"""SD-card image backend registry.

Boards select a backend with ``sdcard_image.type`` in ``board.yaml`` (usually
inherited from ``chips/<chip>/chip.yaml``). Backends
are in-tree domain modules (one per SoC family) so board support code is
reviewed and tested together with the core; boards themselves stay
declarative. Supporting a new SoC family means adding one backend module plus
one entry in ``_BACKEND_MODULES`` — no other core changes.

Backend module protocol (every attribute is required):

- ``CONFIG_KEYS: tuple[str, ...]`` — defconfig keys owned by the backend;
  menuconfig writes them back for machines using this backend. Metadata-only
  backends can expose an empty tuple.
- ``validate_board(board_path, section, machine_name, owner_dirs)`` — validate
  the merged chip + board ``sdcard_image`` mapping; relative paths resolve
  through ``owner_dirs`` (board directory first, then chip directory). Raise
  ``SmartBuildError("CONFIG", ...)`` on violations.
- ``image_basename(machine) -> str`` — primary artifact file name.
- ``create_task(paths, machine, rootfs_image, rootfs_task_ids,
  command_runner=None) -> Task`` — build the real ``sdcard:image`` task.
- ``doctor_checks(paths, machine) -> list`` — backend-specific doctor checks.
- ``kconfig_fragment(machine) -> str`` — extra board Kconfig fragment (for
  backend-owned config keys); empty string when the backend needs none.
"""

import importlib

from ..errors import SmartBuildError

SDCARD_IMAGE_TASK_ID = "sdcard:image"

# SoC family name -> backend module. This table is the only place that knows
# which families exist; everything else dispatches through get_sdcard_backend.
_BACKEND_MODULES = {
    "k230": "smart_build.domains.k230_image",
}

_BACKEND_PROTOCOL = (
    "CONFIG_KEYS",
    "validate_board",
    "image_basename",
    "create_task",
    "doctor_checks",
    "kconfig_fragment",
)


def supported_sdcard_types():
    return frozenset(_BACKEND_MODULES)


def get_sdcard_backend(type_name):
    module_name = _BACKEND_MODULES.get(type_name)
    if module_name is None:
        supported = ", ".join(sorted(_BACKEND_MODULES))
        raise SmartBuildError(
            "CONFIG",
            f"unsupported sdcard_image.type {type_name!r}; supported: {supported}",
        )
    module = importlib.import_module(module_name)
    missing = [name for name in _BACKEND_PROTOCOL if not hasattr(module, name)]
    if missing:
        raise SmartBuildError(
            "CONFIG",
            f"sdcard image backend {module_name} is incomplete; missing: {', '.join(missing)}",
        )
    return module
