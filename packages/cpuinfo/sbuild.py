#!/usr/bin/env python3
"""Build the cpuinfo command-line tool with the target CMake toolchain."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


def required_path(name: str) -> Path:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{name} is required")
    return Path(value)


def reset_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)


def run(command: list[str], cwd: Path, env: dict[str, str] | None = None) -> None:
    command_env = os.environ.copy()
    if env:
        command_env.update(env)
    print("+ " + " ".join(command), flush=True)
    completed = subprocess.run(command, cwd=cwd, env=command_env, check=False)
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


def target_processor() -> str:
    # smart-build exports the processor name from its arch table.
    value = os.environ.get("SMART_BUILD_CMAKE_SYSTEM_PROCESSOR", "")
    if not value:
        raise SystemExit("unsupported CMake target: SMART_BUILD_CMAKE_SYSTEM_PROCESSOR is not set")
    return value


def write_toolchain_file(path: Path) -> None:
    path.write_text(
        "\n".join(
            [
                "set(CMAKE_SYSTEM_NAME Linux)",
                f"set(CMAKE_SYSTEM_PROCESSOR {target_processor()})",
                'set(CMAKE_C_COMPILER "$ENV{CC}")',
                'set(CMAKE_AR "$ENV{AR}")',
                'set(CMAKE_RANLIB "$ENV{RANLIB}")',
                'set(CMAKE_STRIP "$ENV{STRIP}")',
                "set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)",
                "",
            ]
        ),
        encoding="utf-8",
    )


def main() -> int:
    source_dir = required_path("SMART_BUILD_SOURCE_DIR")
    work_dir = required_path("SMART_BUILD_WORK_DIR")
    stage_dir = required_path("SMART_BUILD_STAGE_DIR")
    build_dir = work_dir / "build"
    dest_dir = work_dir / "dest"
    toolchain_file = work_dir / "toolchain.cmake"
    jobs = str(os.cpu_count() or 1)

    reset_dir(build_dir)
    reset_dir(dest_dir)
    reset_dir(stage_dir)
    write_toolchain_file(toolchain_file)

    run(
        [
            "cmake",
            "-S",
            str(source_dir),
            "-B",
            str(build_dir),
            f"-DCMAKE_TOOLCHAIN_FILE={toolchain_file}",
            "-DCMAKE_INSTALL_PREFIX=/usr",
            "-DCMAKE_BUILD_TYPE=Release",
            "-DCPUINFO_BUILD_TOOLS=ON",
            "-DCPUINFO_BUILD_UNIT_TESTS=OFF",
            "-DCPUINFO_BUILD_MOCK_TESTS=OFF",
            "-DCPUINFO_BUILD_BENCHMARKS=OFF",
            "-DCPUINFO_BUILD_PKG_CONFIG=OFF",
        ],
        cwd=work_dir,
    )
    run(["cmake", "--build", str(build_dir), "--parallel", jobs], cwd=work_dir)
    run(
        ["cmake", "--install", str(build_dir)],
        cwd=work_dir,
        env={"DESTDIR": str(dest_dir)},
    )

    installed_tool = dest_dir / "usr/bin/cpu-info"
    staged_tool = stage_dir / "usr/bin/cpuinfo"
    if not installed_tool.is_file():
        raise SystemExit(f"expected installed tool not found: {installed_tool}")
    staged_tool.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(installed_tool, staged_tool)
    staged_tool.chmod(0o755)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
