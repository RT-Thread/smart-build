"""CPU architecture table.

Every architecture-specific value the core needs lives here, keyed by the
``arch`` field of board/chip metadata. Supporting a new CPU architecture is one
new ``Arch`` record; boards, chips and packages never repeat this knowledge.
Package build scripts receive the derived values through ``SMART_BUILD_ARCH``
and ``SMART_BUILD_CMAKE_SYSTEM_PROCESSOR``.
"""

from dataclasses import dataclass

from .errors import SmartBuildError


@dataclass(frozen=True)
class Arch:
    name: str
    # Toolchain triples belonging to this architecture start with one of these.
    triple_prefixes: tuple
    cmake_processor: str
    # readelf "Machine:" display name and lower-case tokens accepted as a match.
    readelf_display: str
    readelf_accepted: tuple
    # RT-Thread Smart SDK library sub-directory used to link BusyBox.
    smart_sdk_arch: str
    busybox_cflags: str = ""
    # 32-bit musl targets need the time64 symbol compatibility shim.
    time64_compat: bool = False


ARCHES = {
    arch.name: arch
    for arch in (
        Arch(
            name="aarch64",
            triple_prefixes=("aarch64-", "arm64-"),
            cmake_processor="aarch64",
            readelf_display="AArch64",
            readelf_accepted=("aarch64",),
            smart_sdk_arch="aarch64/cortex-a",
            busybox_cflags="-march=armv8-a",
        ),
        Arch(
            name="arm",
            triple_prefixes=("arm-",),
            cmake_processor="arm",
            readelf_display="ARM",
            readelf_accepted=("arm",),
            smart_sdk_arch="arm/cortex-a",
            busybox_cflags="-march=armv7-a -msoft-float",
            time64_compat=True,
        ),
        Arch(
            name="riscv64",
            triple_prefixes=("riscv64-",),
            cmake_processor="riscv64",
            readelf_display="RISC-V",
            readelf_accepted=("risc-v", "riscv"),
            smart_sdk_arch="risc-v/rv64gc",
        ),
    )
}


def get_arch(name):
    arch = ARCHES.get(name or "")
    if arch is None:
        supported = ", ".join(sorted(ARCHES))
        raise SmartBuildError("CONFIG", f"unsupported arch {name!r}; supported: {supported}")
    return arch


def arch_for_target(target):
    """Return the Arch owning a toolchain target triple."""
    text = str(target or "").lower()
    for arch in ARCHES.values():
        if text.startswith(arch.triple_prefixes):
            return arch
    raise SmartBuildError("BUILD", f"unsupported target architecture: {target or '<empty>'}")


def arch_for_toolchain(toolchain):
    return arch_for_target(getattr(toolchain, "target", ""))


def arch_env(toolchain):
    """Architecture variables exported to package build scripts."""
    arch = arch_for_toolchain(toolchain)
    return {
        "SMART_BUILD_ARCH": arch.name,
        "SMART_BUILD_CMAKE_SYSTEM_PROCESSOR": arch.cmake_processor,
    }
