from dataclasses import dataclass

from .errors import SmartBuildError
from . import registrations


@dataclass(frozen=True)
class PackageBuildContext:
    paths: object
    name: str
    description: object
    selected: object
    toolchain: object = None
    command_runner: object = None
    env_packages: object = None
    prefix_package_names: tuple = ()


@dataclass(frozen=True)
class PackageBackend:
    create_tasks: object
    describe_tasks: object


PACKAGE_BACKENDS = {}


def register_package_backend(name, create_tasks, describe_tasks):
    if not isinstance(name, str) or not name.isidentifier() or name in PACKAGE_BACKENDS:
        raise SmartBuildError("PACKAGE", f"duplicate or invalid package backend: {name}")
    if not callable(create_tasks) or not callable(describe_tasks):
        raise SmartBuildError("PACKAGE", f"package backend {name} requires build and preview providers")
    PACKAGE_BACKENDS[name] = PackageBackend(create_tasks, describe_tasks)


def package_backend_name(description):
    registrations.load_registrations(registrations.PACKAGE_BACKEND_MODULES)
    build = description.data.get("build")
    if not isinstance(build, dict):
        raise SmartBuildError("PACKAGE", f"{description.path}: build must be a mapping")
    names = [name for name in PACKAGE_BACKENDS if name != "native" and name in build]
    if len(names) > 1:
        raise SmartBuildError("PACKAGE", f"{description.path}: multiple package build backends: {', '.join(names)}")
    if names:
        return names[0]
    if set(build) <= {"objects", "static_library", "shared_library", "host_tool", "target"}:
        return "native"
    raise SmartBuildError("PACKAGE", f"{description.path}: unsupported package build backend")
