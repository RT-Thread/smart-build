import hashlib
import json
from copy import deepcopy
from pathlib import Path

from ..errors import SmartBuildError
from .atomic import write_json_atomic
from .fingerprints import input_record, path_record


CACHE_SCHEMA_VERSION = 2


class Cache:
    def __init__(self, stamp_dir):
        self.stamp_dir = Path(stamp_dir)

    def read_hit(self, task, dependencies=None):
        if task.cache_policy != "inputs":
            return None
        try:
            stamp = json.loads(self.stamp_path(task).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(stamp, dict):
            return None
        if (
            stamp.get("schema_version") != CACHE_SCHEMA_VERSION
            or stamp.get("task_id") != task.id
            or stamp.get("status") != "success"
            or not isinstance(stamp.get("metadata"), dict)
            or stamp.get("metadata_sha256") != _metadata_sha256(stamp["metadata"])
            or stamp.get("signature") != self.signature(task, dependencies)
        ):
            return None
        outputs = self.output_records(task)
        if not all(path.exists() for path in task.outputs):
            return None
        if stamp.get("outputs") != outputs:
            return None
        return deepcopy(stamp["metadata"])

    def is_hit(self, task, dependencies=None):
        return self.read_hit(task, dependencies) is not None

    def invalidate(self, task):
        self.stamp_path(task).unlink(missing_ok=True)

    def write(self, task, metadata=None, signature=None, dependencies=None):
        if task.cache_policy != "inputs":
            return
        current = self.signature(task, dependencies)
        if signature is not None and signature != current:
            self.invalidate(task)
            return
        if not all(path.exists() for path in task.outputs):
            self.invalidate(task)
            return
        payload = {
            "schema_version": CACHE_SCHEMA_VERSION,
            "task_id": task.id,
            "status": "success",
            "signature": current,
            "outputs": self.output_records(task),
            "metadata": dict(task.manifest_fields if metadata is None else metadata),
        }
        payload["metadata_sha256"] = _metadata_sha256(payload["metadata"])
        write_json_atomic(self.stamp_path(task), payload)

    def signature(self, task, dependencies=None):
        payload = {
            "schema_version": CACHE_SCHEMA_VERSION,
            "id": task.id,
            "domain": task.domain,
            "action": task.action,
            "inputs": [input_record(path) for path in task.inputs],
            "outputs": [str(path) for path in task.outputs],
            "deps": list(task.deps),
            "dependency_metadata": dependencies or {},
            "workdir": str(task.workdir),
            "run_class": task.run_class,
            "output_policy": task.output_policy,
            "command_hash": task.command_hash(),
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def output_records(self, task):
        if task.output_policy == "exists":
            return [{"path": str(path), "exists": path.exists()} for path in task.outputs]
        return [self._output_record(path) for path in task.outputs]

    def _output_record(self, path):
        # Directory outputs (installed trees) contain symlinks; record what the
        # referents hold so a corrupted target is not hidden by a cache hit.
        if path.is_symlink():
            record = input_record(path)
        else:
            record = path_record(path)
            if path.is_dir():
                links = {}
                for entry in record.get("entries", ()):
                    if entry.get("type") != "symlink":
                        continue
                    try:
                        links[entry["path"]] = input_record(path / entry["path"])
                    except SmartBuildError:
                        # A dangling or cyclic link is already covered by its
                        # target text in the directory record.
                        continue
                if links:
                    record["link_referents"] = links
        return {key: value for key, value in record.items() if key != "entries"}

    def stamp_path(self, task):
        digest = hashlib.sha256(task.id.encode("utf-8")).hexdigest()[:16]
        prefix = "".join(char if char.isalnum() or char in "._-" else "_" for char in task.id)
        return self.stamp_dir / f"{prefix[:40] or 'task'}-{digest}.json"


def _metadata_sha256(metadata):
    encoded = json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
