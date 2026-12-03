import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from ..cache import path_record
from ..config import load_machine_config
from ..configure import (
    ConfigurationSpec,
    ConfigurationSync,
    execute_configuration,
    toolchain_configuration_env,
)
from ..env_packages import (
    EnvPackages,
    read_env_package_state,
    read_recorded_env_package_paths,
    validate_package_update_output,
)
from ..errors import SmartBuildError
from ..machines import load_machine
from ..engine.tasks import Task
from .sources import RT_THREAD_TASK_ID
from .toolchain import toolchain_task_fields


KERNEL_PACKAGE_TASK_ID = "kernel:packages:update"
KERNEL_TASK_ID = "kernel:build"


def kernel_tasks(paths, toolchain=None, command_runner=None, env_packages=None, verbose=False):
    context = _resolve_kernel_context(paths)
    packages = (env_packages or EnvPackages.discover()).validate()
    fields = toolchain_task_fields(toolchain)
    package_commands = _package_commands(context["bsp"], packages)
    build_commands = _build_commands(context["bsp"], verbose=verbose)
    package_manifest = {
        **packages.manifest_record(),
        "config": str(context["bsp"] / ".config"),
        "state": str(context["bsp"] / "packages" / "pkgs.json"),
        "packages": [],
        "removed": [],
    }
    common_env = {"MACHINE": paths.machine, **fields["env"]}
    package_task = Task(
        id=KERNEL_PACKAGE_TASK_ID,
        domain="kernel",
        action="packages-update",
        inputs=[
            context["defconfig"],
            context["bsp"] / "SConstruct",
            packages.command,
            packages.index / "Kconfig",
        ],
        outputs=[paths.stamps_dir / "kernel-packages.ok"],
        deps=["toolchain:check", RT_THREAD_TASK_ID],
        workdir=paths.work_dir / "kernel-packages",
        env=common_env,
        run_class="serial",
        cache_policy="never",
        log_path=paths.logs_dir / "kernel-packages.log",
        executor=_make_package_executor(context, packages, package_commands, command_runner),
        cache_extra={
            **fields["cache_extra"],
            "defconfig": path_record(context["defconfig"]),
            "commands": [list(command) for command in package_commands],
            "env_packages": packages.manifest_record(),
        },
        manifest_fields={
            **fields["manifest_fields"],
            "kernel_packages": package_manifest,
        },
    )
    kernel_manifest = {
        **fields["manifest_fields"],
        "source": _source_record(context["source"]),
        "bsp": str(context["bsp"]),
        "defconfig": str(context["defconfig"]),
        "commands": [list(command) for command in build_commands],
        "overlays": _overlay_manifest(context),
    }
    kernel_task = Task(
        id=KERNEL_TASK_ID,
        domain="kernel",
        action="build",
        inputs=[
            context["defconfig"],
            context["bsp"] / "SConstruct",
            *_overlay_inputs(context),
        ],
        outputs=[paths.images_dir / "rtthread.bin"],
        deps=[KERNEL_PACKAGE_TASK_ID],
        workdir=paths.work_dir / "kernel-build",
        env=common_env,
        run_class="build",
        cache_policy="never",
        log_path=paths.logs_dir / "kernel-build.log",
        executor=_make_kernel_executor(context, build_commands, command_runner),
        cache_extra={
            **fields["cache_extra"],
            "source": kernel_manifest["source"],
            "bsp": str(context["bsp"]),
            "defconfig": path_record(context["defconfig"]),
            "commands": kernel_manifest["commands"],
        },
        manifest_fields=kernel_manifest,
    )
    return [package_task, kernel_task]


def kernel_configuration(paths, toolchain=None, command_runner=None):
    context = _resolve_kernel_context(paths)
    packages = EnvPackages.discover().validate()
    _validate_kernel_context(context)
    resolved_toolchain = toolchain
    if resolved_toolchain is None:
        from .toolchain import resolve_toolchain

        resolved_toolchain = resolve_toolchain(machine=load_machine(paths.root, paths.machine))
    env = toolchain_configuration_env(
        paths,
        resolved_toolchain,
        SMART_BUILD_SOURCE_DIR=context["source"],
        SMART_BUILD_WORK_DIR=context["bsp"],
        SMART_BUILD_BSP_DIR=context["bsp"],
        SMART_BUILD_CONFIG_PATH=context["defconfig"],
    )
    spec = ConfigurationSpec(
        target="kernel",
        command=("scons", "--menuconfig"),
        workdir=context["bsp"],
        env=packages.environment(env),
        sync=(
            ConfigurationSync(
                source=context["bsp"] / ".config",
                destination=context["defconfig"],
            ),
        ),
    )
    return execute_configuration(spec, command_runner=command_runner)


def _make_package_executor(context, packages, commands, command_runner):
    runner = command_runner or _run_command

    def executor(task, log):
        _validate_kernel_context(context)
        packages.validate()
        _copy_defconfig(context["defconfig"], context["bsp"] / ".config", log)
        env = packages.environment(_kernel_env(task.env))
        env["BSP_DIR"] = str(context["bsp"])
        removed = _remove_unrecorded_kernel_packages(
            context["bsp"],
            read_recorded_env_package_paths(
                context["bsp"],
                state_label="kernel package",
                missing_ok=True,
            ),
            "before-update",
            log,
        )
        completed = _run_commands(task, commands[:1], context["bsp"], env, runner, log)
        completed.extend(_run_commands(task, commands[1:], context["bsp"], env, runner, log))
        _restore_kernel_package_config(context, log)
        _regenerate_rtconfig(context, task, env, runner, log)
        validate_package_update_output(completed[0])
        package_state = _read_package_state(context["bsp"])
        removed.extend(
            _remove_unrecorded_kernel_packages(
                context["bsp"],
                [item["installed_path"] for item in package_state],
                "after-update",
                log,
            )
        )
        record = {
            **packages.manifest_record(),
            "config": str(context["bsp"] / ".config"),
            "state": str(context["bsp"] / "packages" / "pkgs.json"),
            "packages": package_state,
            "removed": removed,
        }
        task.manifest_fields["kernel_packages"] = record
        marker = task.outputs[0]
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        log.write(f"wrote kernel package state: {marker}\n")
        return 0

    return executor


def _make_kernel_executor(context, commands, command_runner):
    runner = command_runner or _run_command

    def executor(task, log):
        _validate_kernel_context(context)
        overlay_manifest = _apply_machine_overlays(context, log)
        _run_commands(task, commands, context["bsp"], _kernel_env(task.env), runner, log)

        source_bin = context["bsp"] / "rtthread.bin"
        if not source_bin.is_file():
            raise SmartBuildError("BUILD", f"kernel build did not create rtthread.bin: {source_bin}")
        output = task.outputs[0]
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_bin, output)
        log.write(f"installed rtthread.bin: {output}\n")
        task.manifest_fields["source"] = _source_record(context["source"])
        task.manifest_fields["artifact"] = {
            "path": str(output),
            "sha256": path_record(output).get("sha256"),
        }
        task.manifest_fields["overlays"] = overlay_manifest
        return 0

    return executor


def _resolve_kernel_context(paths):
    source = paths.root / "rt-thread"
    machine = load_machine(paths.root, paths.machine)
    config_values = load_machine_config(paths.root, paths.machine)
    defconfig = machine.kernel_defconfig
    bsp = source / "bsp" / _kernel_bsp(paths, config_values, machine)
    return {
        "source": source,
        "bsp": bsp,
        "defconfig": defconfig,
        # Chip overlay first, then the board overlay so boards can override.
        "overlay_dirs": machine.kernel_overlay_dirs(),
    }


def _validate_kernel_context(context):
    source = context["source"]
    bsp = context["bsp"]
    defconfig = context["defconfig"]
    if not source.is_dir() or not (source / "bsp").is_dir():
        raise SmartBuildError("SOURCE", f"RT-Thread source missing bsp directory: {source}")
    if not bsp.is_dir() or not (bsp / "SConstruct").is_file():
        raise SmartBuildError("SOURCE", f"RT-Thread BSP missing SConstruct: {bsp}")
    if not defconfig.is_file():
        raise SmartBuildError("SOURCE", f"kernel defconfig not found: {defconfig}")


def _kernel_bsp(paths, config_values, machine):
    # BSP is board/chip metadata; a defconfig value is only a consistency check.
    config_bsp = config_values.get("BSP", "").strip() or machine.bsp
    if config_bsp != machine.bsp:
        raise SmartBuildError(
            "CONFIG",
            "machine {machine} BSP mismatch: metadata uses {metadata_bsp}, "
            "defconfig uses {config_bsp}".format(
                machine=paths.machine,
                metadata_bsp=machine.bsp,
                config_bsp=config_bsp,
            ),
        )
    return machine.bsp


def _copy_defconfig(source, destination, log):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    log.write(f"copied defconfig: {source} -> {destination}\n")


def _restore_kernel_package_config(context, log):
    """Keep Env package selections after SCons normalizes the BSP config."""
    config_path = context["bsp"] / ".config"
    defconfig = context["defconfig"]
    managed_prefixes = ("CONFIG_PKG_", "CONFIG_RT_USING_DFS_")

    def config_key(line):
        text = line.strip()
        if text.startswith("CONFIG_"):
            return text.split("=", 1)[0]
        if text.startswith("# CONFIG_") and text.endswith(" is not set"):
            return text[2 : -len(" is not set")]
        return None

    package_lines = []
    for line in defconfig.read_text(encoding="utf-8").splitlines():
        key = config_key(line)
        if key and key.startswith(managed_prefixes):
            package_lines.append(line)

    current_lines = config_path.read_text(encoding="utf-8").splitlines()
    current_lines = [
        line
        for line in current_lines
        if not (config_key(line) or "").startswith(managed_prefixes)
    ]
    config_path.write_text("\n".join([*current_lines, *package_lines]) + "\n", encoding="utf-8")
    log.write(f"restored Env package config: {config_path}\n")


def _regenerate_rtconfig(context, task, env, runner, log):
    utility = context["source"] / "tools" / "env_utility.py"
    if not utility.is_file():
        return
    command = (
        sys.executable,
        "-c",
        "from env_utility import mk_rtconfig; mk_rtconfig('.config')",
    )
    command_env = dict(env)
    pythonpath = str(utility.parent)
    existing = command_env.get("PYTHONPATH")
    command_env["PYTHONPATH"] = (
        pythonpath if not existing else f"{pythonpath}{os.pathsep}{existing}"
    )
    completed = runner(list(command), cwd=context["bsp"], env=command_env)
    _write_completed_command(log, command, context["bsp"], completed)
    if completed.returncode != 0:
        raise SmartBuildError(
            "BUILD",
            f"task {task.id} failed to regenerate rtconfig.h: exit code "
            f"{completed.returncode} log={task.log_path}",
        )


def _overlay_sources(context):
    """Return (relative, source) pairs; later directories override earlier ones."""
    chosen = {}
    for overlay_dir in context["overlay_dirs"]:
        if not overlay_dir.is_dir():
            continue
        for source in sorted(path for path in overlay_dir.rglob("*") if path.is_file()):
            relative = source.relative_to(overlay_dir)
            if relative.parts and relative.parts[0] == "packages":
                raise SmartBuildError(
                    "CONFIG",
                    f"kernel overlay must not modify Env-managed packages: {source}",
                )
            chosen[relative] = source
    return [(relative, chosen[relative]) for relative in sorted(chosen)]


def _apply_machine_overlays(context, log):
    manifest = _overlay_manifest(context)
    for relative, source in _overlay_sources(context):
        destination = context["bsp"] / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        manifest["files"].append(
            {
                "source": str(source),
                "destination": str(destination),
                "sha256": path_record(destination).get("sha256"),
            }
        )
        log.write(f"applied kernel overlay: {source} -> {destination}\n")
    return manifest


def _overlay_inputs(context):
    return [source for _, source in _overlay_sources(context)]


def _overlay_manifest(context):
    dirs = [str(path) for path in context["overlay_dirs"]]
    return {"source_dir": dirs[-1] if dirs else None, "source_dirs": dirs, "files": []}


def _package_commands(bsp, packages):
    return (
        (str(packages.command), "--force-update"),
        ("scons", "--pyconfig-silent", "-C", str(bsp)),
    )


def _build_commands(bsp, verbose=False):
    if verbose:
        return (("scons", "--verbose", "-C", str(bsp)),)
    return (("scons", "-C", str(bsp)),)


def _read_package_state(bsp):
    return read_env_package_state(
        bsp,
        state_label="kernel package",
        config_label="the BSP .config",
    )


def _remove_unrecorded_kernel_packages(bsp, recorded_paths, phase, log):
    packages_dir = Path(bsp) / "packages"
    if not packages_dir.exists():
        return []
    if packages_dir.is_symlink() or not packages_dir.is_dir():
        raise SmartBuildError("BUILD", f"unsafe RT-Thread packages directory: {packages_dir}")

    recorded_names = {Path(path).name for path in recorded_paths}
    removed = []
    for candidate in sorted(packages_dir.iterdir(), key=lambda path: path.name):
        if candidate.name in recorded_names:
            continue
        if not candidate.is_symlink() and not candidate.is_dir():
            continue
        if not (candidate / "SConscript").is_file():
            continue

        message = (
            "removing unrecorded RT-Thread kernel package "
            f"during {phase}: {candidate}"
        )
        _write_warning(log, message)
        try:
            if candidate.is_symlink():
                candidate.unlink()
            else:
                shutil.rmtree(candidate)
        except OSError as exc:
            raise SmartBuildError(
                "BUILD",
                f"failed to remove unrecorded RT-Thread kernel package {candidate}: {exc}",
            ) from exc
        removed.append({"path": str(candidate), "phase": phase})
    return removed


def _write_warning(log, message):
    text = f"warning: {message}\n"
    log.write(text)
    if not getattr(log, "mirrors_console", False):
        console_message = getattr(log, "console_message", None)
        if console_message is None:
            print(text, end="")
        else:
            console_message(text)


def _run_commands(task, commands, cwd, env, runner, log):
    results = []
    for command in commands:
        completed = runner(list(command), cwd=cwd, env=env)
        _write_completed_command(log, command, cwd, completed)
        if completed.returncode != 0:
            raise SmartBuildError(
                "BUILD",
                "task {task_id} command failed: command={command} workdir={workdir} "
                "exit code {exit_code} log={log_path}".format(
                    task_id=task.id,
                    command=" ".join(str(part) for part in command),
                    workdir=cwd,
                    exit_code=completed.returncode,
                    log_path=task.log_path,
                ),
            )
        results.append(completed)
    return results


def _kernel_env(task_env):
    env = os.environ.copy()
    env.update({key: str(value) for key, value in task_env.items()})
    for key in ("CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS"):
        env.pop(key, None)
    return env


def _run_command(command, cwd, env):
    try:
        return subprocess.run(
            command,
            cwd=cwd,
            env=env,
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    except OSError as exc:
        raise SmartBuildError("BUILD", f"failed to run kernel command {command}: {exc}") from exc


def _write_completed_command(log, command, cwd, completed):
    log.write(f"command: {' '.join(str(part) for part in command)}\n")
    log.write(f"workdir: {cwd}\n")
    log.write("summary: command started\n")
    if completed.stdout:
        log.write(completed.stdout)
        if not completed.stdout.endswith("\n"):
            log.write("\n")
    log.write(f"summary: command exit={completed.returncode}\n")
    log.write(f"exit: {completed.returncode}\n")


def _source_record(source):
    record = {"path": str(source), "dirty": None, "revision": None, "git_root": None}
    if not source.exists():
        return record
    git_root = _git_output(source, "rev-parse", "--show-toplevel")
    if not git_root:
        return record
    dirty = _git_output(source, "status", "--porcelain")
    revision = _git_output(source, "rev-parse", "HEAD")
    record["dirty"] = bool(dirty.strip()) if dirty is not None else None
    record["revision"] = revision.strip() if revision else None
    record["git_root"] = git_root.strip()
    return record


def _git_output(path, *args):
    try:
        completed = subprocess.run(
            ["git", "-C", str(path), *args],
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout
