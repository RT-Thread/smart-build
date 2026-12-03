import shutil
from pathlib import Path

from ..arches import arch_for_toolchain
from ..errors import SmartBuildError


def verify_architecture(toolchain, library, runner, workdir, env, log):
    return _verify_elf(toolchain, library, "library", runner, workdir, env, log)


def verify_library_output_architecture(toolchain, library, runner, workdir, env, log):
    library = Path(library)
    if library.name.endswith(".a"):
        return verify_static_archive_architecture(toolchain, library, runner, workdir, env, log)
    return verify_architecture(toolchain, library, runner, workdir, env, log)


def verify_binary_architecture(toolchain, binary, runner, workdir, env, log):
    if binary_artifact_kind(binary) != "elf":
        expected = expected_readelf_machine(toolchain)
        reason = f"{binary} is not an ELF executable"
        log.write(f"architecture check skipped: {reason}\n")
        return {"status": "skipped", "tool": str(tool_path(toolchain, "readelf")),
                "binary": str(binary), "expected_machine": expected["display"], "reason": reason}
    return _verify_elf(toolchain, binary, "binary", runner, workdir, env, log)


def verify_static_archive_architecture(toolchain, archive, runner, workdir, env, log):
    ar_tool = tool_path(toolchain, "ar")
    readelf_tool = tool_path(toolchain, "readelf")
    expected = expected_readelf_machine(toolchain)
    record = {"tool": str(readelf_tool), "archive_tool": str(ar_tool),
              "library": str(archive), "expected_machine": expected["display"]}
    missing = [str(tool) for tool in (ar_tool, readelf_tool) if not tool.is_file()]
    if missing:
        reason = "missing tools: " + ", ".join(missing)
        log.write(f"architecture check skipped: {reason}\n")
        return {**record, "status": "skipped", "reason": reason}
    completed = _inspect([str(ar_tool), "t", str(archive)], runner, workdir, env, log)
    member = first_archive_member(completed.stdout)
    if not member:
        raise SmartBuildError("BUILD", f"architecture check failed for {archive}: archive has no members")
    extract_dir = Path(workdir) / ".smart-build-archive-check"
    if extract_dir.exists():
        shutil.rmtree(extract_dir)
    extract_dir.mkdir(parents=True)
    _inspect([str(ar_tool), "x", str(archive), member], runner, extract_dir, env, log)
    extracted = extract_dir / member
    if not extracted.is_file():
        raise SmartBuildError("BUILD", f"architecture check failed for {archive}: failed to extract {member}")
    actual = _inspect_machine(toolchain, extracted, runner, workdir, env, log)
    _require_machine(archive, actual, expected)
    return {**record, "status": "verified", "member": member, "actual_machine": actual}


def _verify_elf(toolchain, path, field, runner, workdir, env, log):
    tool = tool_path(toolchain, "readelf")
    expected = expected_readelf_machine(toolchain)
    record = {"tool": str(tool), field: str(path), "expected_machine": expected["display"]}
    if not tool.is_file():
        reason = f"{tool} not found"
        log.write(f"architecture check skipped: {reason}\n")
        return {**record, "status": "skipped", "reason": reason}
    actual = _inspect_machine(toolchain, path, runner, workdir, env, log)
    _require_machine(path, actual, expected)
    return {**record, "status": "verified", "actual_machine": actual}


def _inspect_machine(toolchain, path, runner, workdir, env, log):
    command = [str(tool_path(toolchain, "readelf")), "-h", str(path)]
    return readelf_machine(_inspect(command, runner, workdir, inspection_env(env), log).stdout)


def _require_machine(path, actual, expected):
    if not machine_matches(actual, expected["accepted"]):
        raise SmartBuildError(
            "BUILD", f"architecture check failed for {path}: expected {expected['display']}, got {actual or '<unknown>'}",
        )


def _inspect(command, runner, workdir, env, log):
    completed = runner(command, cwd=workdir, env=env)
    log.write(f"command: {' '.join(str(part) for part in command)}\nworkdir: {workdir}\nsummary: command started\n")
    if completed.stdout:
        log.write(completed.stdout)
        if not completed.stdout.endswith("\n"):
            log.write("\n")
    log.write(f"summary: command exit={completed.returncode}\nexit: {completed.returncode}\n")
    if completed.returncode != 0:
        raise SmartBuildError(
            "BUILD", f"architecture check failed: command={' '.join(command)} exit code {completed.returncode} "
            f"log={getattr(log, 'name', '<stream>')}",
        )
    return completed


def binary_artifact_kind(path):
    try:
        with Path(path).open("rb") as stream:
            magic = stream.read(8)
    except OSError as exc:
        raise SmartBuildError("BUILD", f"failed to inspect installed file {path}: {exc}") from exc
    if magic.startswith(b"\x7fELF"):
        return "elf"
    if magic in (b"!<arch>\n", b"!<thin>\n"):
        return "archive"
    return None


def readelf_machine(output):
    for line in str(output).splitlines():
        if "Machine:" in line:
            return line.split("Machine:", 1)[1].strip()
        if ":" in line:
            label, value = line.split(":", 1)
            if "\u67b6\u6784" in label:
                return value.strip()
    return ""


def first_archive_member(output):
    return next((line.strip() for line in str(output).splitlines() if line.strip()), None)


def expected_readelf_machine(toolchain):
    arch = arch_for_toolchain(toolchain)
    return {"display": arch.readelf_display, "accepted": arch.readelf_accepted}


def machine_matches(actual, accepted):
    return any(token in str(actual).strip().lower() for token in accepted)


def tool_path(toolchain, tool):
    return Path(toolchain.bin_dir) / f"{toolchain.prefix}{tool}"


def inspection_env(env):
    return {**env, "LC_ALL": "C", "LANG": "C", "LANGUAGE": "C"}
