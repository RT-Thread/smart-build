from ..errors import SmartBuildError
from .atomic import write_json_atomic
from .fingerprints import path_record


def write_manifest(path, config, tasks, artifacts, host_tools, extra_sections=None, results=()):
    results_by_id = {result.task_id: result for result in results}
    records = [path_record(artifact) for artifact in artifacts]
    for record in records:
        record["checksum"] = {"sha256": record.get("sha256")}
    tools = {name: path_record(value) for name, value in host_tools.items()}
    data = {
        "schema_version": 1,
        "config": dict(config),
        "tasks": [task.manifest_record(results_by_id.get(task.id)) for task in tasks],
        "artifacts": records,
        "host_tools": {name: str(value) for name, value in host_tools.items()},
        "host_tool_checksums": {name: record.get("sha256") for name, record in tools.items()},
        "host_tool_content_checksums": {name: record.get("content_sha256") for name, record in tools.items()},
        "checksums": {record["path"]: record["sha256"] for record in records if record.get("sha256")},
        "content_checksums": {
            record["path"]: record["content_sha256"] for record in records if record.get("content_sha256")
        },
    }
    for name, value in (extra_sections or {}).items():
        if name in data:
            raise SmartBuildError("BUILD", f"manifest section is reserved: {name}")
        data[name] = value
    write_json_atomic(path, data)
