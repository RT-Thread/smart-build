from contextvars import ContextVar
from dataclasses import dataclass, field
from contextlib import contextmanager

from .errors import SmartBuildError
from .package_metadata import (
    PackageMetadata,
    load_all_package_metadata,
    package_option_symbol,
    package_symbol,
)


TOOLCHAIN_CAPABILITIES = frozenset({"libc"})
_active_selection = ContextVar("smart_build_package_selection", default=None)


@dataclass(frozen=True)
class ResolvedPackage:
    name: str
    version: str
    options: dict
    metadata: PackageMetadata
    dependencies: tuple[str, ...] = ()


@dataclass(frozen=True)
class PackageSelection:
    packages: tuple[ResolvedPackage, ...]
    by_name: dict
    providers: dict = field(default_factory=dict)

    @property
    def package_names(self):
        return [package.name for package in self.packages]

    def dependency_closure(self, name):
        result = []
        visited = {name}

        def visit(dependency):
            if dependency in visited:
                return
            visited.add(dependency)
            result.append(dependency)
            for child in self.by_name[dependency].dependencies:
                visit(child)

        for dependency in self.by_name[name].dependencies:
            visit(dependency)
        return tuple(result)


def current_package_selection():
    return _active_selection.get()


@contextmanager
def use_package_selection(selection):
    token = _active_selection.set(selection)
    try:
        yield selection
    finally:
        _active_selection.reset(token)


def resolve_package_selection(root, package_names, values, external_capabilities=TOOLCHAIN_CAPABILITIES):
    package_names = tuple(package_names)
    metadata = {package.name: package for package in load_all_package_metadata(root)}
    candidates = {}
    for package in metadata.values():
        for provided in package.provides:
            candidates.setdefault(provided, []).append(package.name)
    providers = {}
    selected = []
    selected_names = set()
    package_requirements = {}
    dependencies = {}

    def resolve(raw_name, external=False):
        if raw_name in metadata:
            return raw_name
        choices = candidates.get(raw_name, [])
        explicit = [name for name in choices if name in package_names]
        if len(explicit) == 1:
            choices = explicit
        if len(choices) > 1:
            raise SmartBuildError("PACKAGE", f"ambiguous provider for {raw_name}: {', '.join(choices)}")
        if choices:
            providers[raw_name] = choices[0]
            return choices[0]
        if external and raw_name in external_capabilities:
            return None
        raise SmartBuildError("PACKAGE", f"selected package or dependency not found: {raw_name}")

    def include(raw_name, required_version=None, external=False):
        provider = resolve(raw_name, external)
        if provider is None:
            return None
        _record_version_requirement(package_requirements, provider, required_version)
        if provider in selected_names:
            return provider
        selected_names.add(provider)
        selected.append(provider)
        package = metadata[provider]
        edges = []
        for dependency, external in (
            *((item, False) for item in package.host_depends),
            *((item, True) for item in package.depends),
            *((item, False) for item in package.selects),
        ):
            name = include(
                dependency, _required_version(values, dependency),
                external=external,
            )
            if name is not None and name not in edges:
                edges.append(name)
        dependencies[provider] = tuple(edges)
        return provider

    for package_name in package_names:
        include(package_name, _required_version(values, package_name))

    _reject_conflicts(selected, metadata)
    resolved = tuple(
        ResolvedPackage(
            name=name,
            version=_selected_version(metadata[name], values, package_requirements.get(name)),
            options=_selected_options(metadata[name], values),
            metadata=metadata[name],
            dependencies=dependencies[name],
        )
        for name in selected
    )
    selection = PackageSelection(packages=resolved, by_name={package.name: package for package in resolved}, providers=providers)
    _reject_dependency_cycles(selection)
    return selection


def _reject_dependency_cycles(selection):
    visited = set()
    active = []

    def visit(name):
        if name in active:
            raise SmartBuildError("PACKAGE", f"package dependency cycle: {' -> '.join([*active, name])}")
        if name in visited:
            return
        active.append(name)
        for dependency in selection.by_name[name].dependencies:
            visit(dependency)
        active.pop()
        visited.add(name)

    for name in selection.by_name:
        visit(name)


def _record_version_requirement(requirements, package_name, required_version):
    if required_version is None:
        return
    existing = requirements.get(package_name)
    if existing is not None and existing != required_version:
        raise SmartBuildError(
            "PACKAGE",
            f"version conflict for {package_name}: {existing} vs {required_version}",
        )
    requirements[package_name] = required_version


def _required_version(values, package_name):
    return values.get(f"{package_symbol(package_name)}_REQUIRE_VERSION")


def _selected_version(metadata, values, required_version):
    if metadata.kconfig.mode == "native":
        version = required_version or metadata.default_version
        if version != metadata.default_version:
            raise SmartBuildError("PACKAGE", f"{metadata.name}: unsupported version {version}")
        return version
    symbol = f"{package_symbol(metadata.name)}_VERSION"
    version = values.get(symbol, required_version or metadata.default_version)
    if required_version is not None and version != required_version:
        raise SmartBuildError(
            "PACKAGE",
            f"version conflict for {metadata.name}: selected {version} but required {required_version}",
        )
    if version not in metadata.versions:
        raise SmartBuildError("PACKAGE", f"{metadata.name}: unsupported version {version}")
    return version


def _selected_options(metadata, values):
    result = {}
    for option in metadata.options:
        symbol = package_option_symbol(metadata.name, option.name)
        raw_value = values.get(symbol)
        if option.type == "bool":
            result[option.name] = _bool_value(raw_value, option.default)
        elif option.type == "choice":
            value = raw_value if raw_value is not None else option.default
            if value not in option.choices:
                raise SmartBuildError("PACKAGE", f"{metadata.name}: option {option.name} unsupported value {value}")
            result[option.name] = value
        else:
            result[option.name] = raw_value if raw_value is not None else option.default
    return result


def _bool_value(value, default):
    if value is None:
        return bool(default)
    return str(value).strip().lower() in {"y", "yes", "true", "1"}


def _reject_conflicts(selected, metadata):
    for name in selected:
        package = metadata[name]
        for conflict in package.conflicts:
            conflicting = {
                item for item in selected
                if item == conflict or conflict in metadata[item].provides
            }
            if conflicting - {name}:
                raise SmartBuildError("PACKAGE", f"package conflict: {name} conflicts with {conflict}")
