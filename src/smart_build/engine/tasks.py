import hashlib
import inspect
import json
import marshal
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import SmartBuildError
from .fingerprints import content_sha256, input_record, path_record, resolve_path


VALID_RUN_CLASSES = {"fetch", "build", "serial"}
VALID_CACHE_POLICIES = {"inputs", "never"}
VALID_OUTPUT_POLICIES = {"content", "exists"}


@dataclass(frozen=True)
class ArtifactRef:
    producer: str
    path: Path


@dataclass(frozen=True)
class Task:
    id: str
    domain: str
    action: str
    inputs: tuple = ()
    outputs: tuple = ()
    deps: tuple = ()
    workdir: Path = Path(".")
    env: dict = field(default_factory=dict)
    run_class: str = "build"
    cache_policy: str = "inputs"
    log_path: Path = Path("task.log")
    executor: object = None
    command: tuple = ()
    cache_extra: dict = field(default_factory=dict)
    manifest_fields: dict = field(default_factory=dict)
    # Run-only facts such as "reused a local archive" must not enter the cache
    # signature, or an unchanged second build would miss and rebuild.
    provenance_fields: tuple = ()
    placeholder: bool = False
    output_policy: str = "content"
    recipe_version: str = "1"
    implementation_inputs: tuple = ()

    def __post_init__(self):
        for name in ("id", "domain", "action"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name):
                raise SmartBuildError("TASK", f"task {name} is required")
        for name, choices in (
            ("run_class", VALID_RUN_CLASSES),
            ("cache_policy", VALID_CACHE_POLICIES),
            ("output_policy", VALID_OUTPUT_POLICIES),
        ):
            if getattr(self, name) not in choices:
                raise SmartBuildError("TASK", f"task {self.id} has unsupported {name} {getattr(self, name)}")
        if self.command and self.executor is not None:
            raise SmartBuildError("TASK", f"task {self.id} declares both command and executor")
        for name in ("inputs", "outputs", "implementation_inputs"):
            object.__setattr__(self, name, tuple(Path(path) for path in getattr(self, name)))
        object.__setattr__(self, "deps", tuple(self.deps))
        object.__setattr__(self, "workdir", Path(self.workdir))
        object.__setattr__(self, "log_path", Path(self.log_path))
        object.__setattr__(self, "command", tuple(str(part) for part in self.command))
        object.__setattr__(self, "provenance_fields", tuple(str(path) for path in self.provenance_fields))
        for name in ("env", "cache_extra", "manifest_fields"):
            object.__setattr__(self, name, deepcopy(dict(getattr(self, name))))

    def cache_metadata(self, metadata):
        """Drop run provenance from metadata before it enters a cache signature."""
        return _without_paths(metadata, _field_paths(metadata, self.provenance_fields))

    def command_hash(self):
        payload = {
            "command": self.command,
            "env": self.env,
            "cache_extra": self.cache_extra,
            "recipe_version": self.recipe_version,
            "implementation_inputs": [input_record(path) for path in self.implementation_inputs],
            "executor": _executor_fingerprint(self.executor),
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def manifest_record(self, result=None):
        records = {str(path): path_record(path) for path in self.outputs}
        return {
            "id": self.id, "domain": self.domain, "action": self.action,
            "inputs": [str(path) for path in self.inputs],
            "outputs": [str(path) for path in self.outputs],
            "deps": list(self.deps), "workdir": str(self.workdir),
            "env": dict(sorted(self.env.items())),
            "run_class": self.run_class, "cache_policy": self.cache_policy,
            "output_policy": self.output_policy, "recipe_version": self.recipe_version,
            "log_path": str(self.log_path), "command_hash": self.command_hash(),
            "manifest_fields": deepcopy(self.manifest_fields if result is None else result.metadata),
            "output_checksums": {path: record["sha256"] for path, record in records.items() if record.get("sha256")},
            "output_content_checksums": {
                path: record["content_sha256"] for path, record in records.items() if record.get("content_sha256")
            },
        }


class TaskExecution:
    """Mutable execution payload; the task declaration stays unchanged."""

    def __init__(self, task, results=None):
        self.task = task
        self.env = deepcopy(task.env)
        self.cache_extra = deepcopy(task.cache_extra)
        self.manifest_fields = deepcopy(task.manifest_fields)
        self._results = results if results is not None else {}

    def __getattr__(self, name):
        return getattr(self.task, name)

    def cache_metadata(self):
        """Signature metadata without run provenance such as reuse flags."""
        return self.task.cache_metadata(self.manifest_fields)

    def dependency_metadata(self, task_id):
        if task_id not in self.task.deps:
            raise SmartBuildError("TASK", f"task {self.id} has no dependency {task_id}")
        try:
            return deepcopy(self._results[task_id].metadata)
        except KeyError as exc:
            raise SmartBuildError("TASK", f"task {self.id} missing dependency result {task_id}") from exc


class TaskGraph:
    def __init__(self, tasks):
        self.tasks = list(tasks)
        self.by_id = {}
        for task in self.tasks:
            if task.id in self.by_id:
                raise SmartBuildError("TASK", f"duplicate task id {task.id}")
            self.by_id[task.id] = task

    def artifact(self, task_id, index=0):
        try:
            return ArtifactRef(task_id, self.by_id[task_id].outputs[index])
        except (KeyError, IndexError) as exc:
            raise SmartBuildError("TASK", f"missing artifact {task_id}[{index}]") from exc

    def validate_outputs(self, root=None):
        owners = {}
        try:
            root = resolve_path(root) if root is not None else None
        except (OSError, RuntimeError) as exc:
            raise SmartBuildError("TASK", f"cannot resolve output root {root}: {exc}") from exc
        for task in self.tasks:
            entries = [("output", path) for path in task.outputs] + [("log", task.log_path)]
            for role, path in entries:
                try:
                    resolved = resolve_path(path)
                except (OSError, RuntimeError) as exc:
                    raise SmartBuildError("TASK", f"cannot resolve task {task.id} {role} {path}: {exc}") from exc
                if root is not None and (resolved == root or not resolved.is_relative_to(root)):
                    raise SmartBuildError("TASK", f"task {task.id} writes outside {root}: {path}")
                owner = owners.get(resolved)
                if owner is not None and owner[0] != task.id:
                    raise SmartBuildError("TASK", f"multiple task owners for {path}: {owner[0]}, {task.id}")
                if owner is not None and owner[1] != role:
                    raise SmartBuildError("TASK", f"task {task.id} shares its output and log path: {path}")
                owners[resolved] = (task.id, role)

    def topological_order(self):
        order_index = {task.id: index for index, task in enumerate(self.tasks)}
        indegree = {task.id: 0 for task in self.tasks}
        children = {task.id: [] for task in self.tasks}
        missing = []
        for task in self.tasks:
            for dep in task.deps:
                if dep not in self.by_id:
                    missing.append(f"{task.id}->{dep}")
                else:
                    indegree[task.id] += 1
                    children[dep].append(task.id)
        if missing:
            raise SmartBuildError("TASK", f"missing task dependencies: {', '.join(missing)}")
        ready = [task.id for task in self.tasks if indegree[task.id] == 0]
        result = []
        while ready:
            task_id = ready.pop(0)
            result.append(self.by_id[task_id])
            for child_id in children[task_id]:
                indegree[child_id] -= 1
                if indegree[child_id] == 0:
                    ready.append(child_id)
            ready.sort(key=order_index.__getitem__)
        if len(result) != len(self.tasks):
            blocked = [task_id for task_id, degree in indegree.items() if degree]
            raise SmartBuildError("TASK", f"cycle detected in task graph: {', '.join(blocked)}")
        return result

    def has_only_placeholders(self):
        return bool(self.tasks) and all(task.placeholder for task in self.tasks)


def _field_paths(mapping, paths):
    """Resolve dotted provenance paths, keeping only those present in mapping."""
    resolved = set()
    for path in paths:
        parts = tuple(part for part in str(path).split(".") if part)
        current = mapping
        for part in parts[:-1]:
            if not isinstance(current, dict) or part not in current:
                current = None
                break
            current = current[part]
        if parts and isinstance(current, dict) and parts[-1] in current:
            resolved.add(parts)
    return frozenset(resolved)


def _without_paths(mapping, paths):
    if not paths:
        return deepcopy(mapping)
    result = deepcopy(mapping)
    for path in sorted(paths, key=len, reverse=True):
        current = result
        for part in path[:-1]:
            current = current.get(part) if isinstance(current, dict) else None
            if current is None:
                break
        if isinstance(current, dict):
            current.pop(path[-1], None)
    return result


def _executor_fingerprint(executor):
    if executor is None:
        return None
    record = {
        "module": getattr(executor, "__module__", ""),
        "qualname": getattr(executor, "__qualname__", type(executor).__qualname__),
    }
    arguments = _executor_arguments(executor)
    if arguments:
        record["arguments"] = arguments
    code = getattr(executor, "__code__", None)
    if code is not None:
        record["code_sha256"] = hashlib.sha256(marshal.dumps(code)).hexdigest()
        record["constants"] = {
            name: cell.cell_contents
            for name, cell in zip(code.co_freevars, executor.__closure__ or ())
            if isinstance(cell.cell_contents, (str, int, float, bool, Path)) or cell.cell_contents is None
        }
    try:
        source = inspect.getsourcefile(executor)
    except TypeError:
        source = None
    if source and Path(source).is_file():
        record["source_sha256"] = content_sha256(source)
    return record


def _executor_arguments(executor):
    """Capture call defaults so parameterised factories cannot reuse stale output."""
    try:
        signature = inspect.signature(executor)
    except (TypeError, ValueError):
        return None
    arguments = {}
    for name, parameter in signature.parameters.items():
        if parameter.default is inspect.Parameter.empty:
            continue
        arguments[name] = _executor_argument_value(parameter.default)
    return arguments or None


def _executor_argument_value(value):
    if isinstance(value, (str, int, float, bool, type(None))):
        return value
    if isinstance(value, Path):
        return {"path": str(value)}
    if isinstance(value, (bytes, bytearray)):
        return {"sha256": hashlib.sha256(bytes(value)).hexdigest(), "size": len(value)}
    if isinstance(value, (tuple, list)):
        return [_executor_argument_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _executor_argument_value(item) for key, item in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted(
            (repr(_executor_argument_value(item)) for item in value),
        )
    return {"type": type(value).__qualname__, "repr": repr(value)}
