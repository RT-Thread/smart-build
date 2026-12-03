import ast
import hashlib
import io
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from smart_build.cache import Cache, content_sha256, path_record, sha256_path
from smart_build.engine.fingerprints import input_record
from smart_build.engine.manifest import write_manifest
from smart_build.engine.tasks import Task, TaskExecution, TaskGraph
from smart_build.errors import SmartBuildError
from smart_build.manifest_sections import task_manifest_sections
from smart_build.scheduler import Scheduler


def _task(root, executor, name="demo", **kwargs):
    return Task(
        id=f"{name}:build", domain=name, action="build",
        outputs=[root / name], workdir=root / "work" / name,
        log_path=root / "logs" / f"{name}.log", executor=executor, **kwargs,
    )


def _run(root, tasks):
    return Scheduler(
        TaskGraph(tasks), Cache(root / "stamps"),
        console=io.StringIO(), output_root=root,
    ).run()


def test_failed_retry_cannot_reuse_previous_success(tmp_path):
    state = {"fail": False, "calls": 0}

    def executor(task, log):
        state["calls"] += 1
        task.outputs[0].write_text("partial" if state["fail"] else "complete")
        if state["fail"]:
            raise SmartBuildError("BUILD", "injected failure")
        return 0

    task = _task(tmp_path, executor)
    cache = Cache(tmp_path / "stamps")
    _run(tmp_path, [task])
    task.outputs[0].unlink()
    state["fail"] = True
    with pytest.raises(SmartBuildError, match="injected failure"):
        _run(tmp_path, [task])
    assert not cache.stamp_path(task).exists()
    assert not cache.is_hit(task)
    state["fail"] = False
    assert _run(tmp_path, [task])[0].status == "success"
    assert state["calls"] == 3
    assert task.outputs[0].read_text() == "complete"


def test_output_corruption_forces_rebuild(tmp_path):
    def executor(task, log):
        task.outputs[0].write_text("correct")
        return 0

    task = _task(tmp_path, executor)
    _run(tmp_path, [task])
    assert _run(tmp_path, [task])[0].status == "skipped"
    task.outputs[0].write_text("corrupt")
    assert _run(tmp_path, [task])[0].status == "success"


@pytest.mark.parametrize("stamp", ["{", "[]", '{"schema_version": 1}', '{"status": "success"}'])
def test_invalid_and_legacy_stamps_are_misses(tmp_path, stamp):
    task = _task(tmp_path, None)
    task.outputs[0].write_text("output")
    cache = Cache(tmp_path / "stamps")
    cache.stamp_path(task).parent.mkdir(parents=True)
    cache.stamp_path(task).write_text(stamp)
    assert not cache.is_hit(task)


def test_valid_json_with_corrupted_cached_metadata_is_a_miss(tmp_path):
    def executor(task, log):
        task.outputs[0].write_text("output")
        task.manifest_fields["architecture"] = "verified"
        return 0

    task = _task(tmp_path, executor)
    _run(tmp_path, [task])
    cache = Cache(tmp_path / "stamps")
    stamp = json.loads(cache.stamp_path(task).read_text())
    stamp["metadata"]["architecture"] = "corrupt"
    cache.stamp_path(task).write_text(json.dumps(stamp))
    assert not cache.is_hit(task)
    assert _run(tmp_path, [task])[0].metadata["architecture"] == "verified"


def test_execution_metadata_is_restored_without_mutating_declaration(tmp_path):
    def executor(task, log):
        task.outputs[0].write_text("output")
        task.manifest_fields["demo"]["architecture"] = "verified"
        return 0

    task = _task(tmp_path, executor, manifest_fields={"demo": {"architecture": "pending"}})
    first = _run(tmp_path, [task])[0]
    second = _run(tmp_path, [replace(task)])[0]
    assert second.status == "skipped"
    assert first.metadata == second.metadata == {"demo": {"architecture": "verified"}}
    assert task.manifest_fields == {"demo": {"architecture": "pending"}}
    second.metadata["demo"]["architecture"] = "tampered"
    assert Cache(tmp_path / "stamps").read_hit(task)["demo"]["architecture"] == "verified"


def test_execution_payload_does_not_alias_declaration_mappings(tmp_path):
    task = _task(tmp_path, None, env={"DEMO": "declared"}, cache_extra={"options": {"enabled": True}})
    execution = TaskExecution(task)
    execution.env["DEMO"] = "runtime"
    execution.cache_extra["options"]["enabled"] = False
    assert task.env["DEMO"] == "declared"
    assert task.cache_extra["options"]["enabled"]


def test_downstream_consumes_cached_dependency_result(tmp_path):
    def producer(task, log):
        task.outputs[0].write_text("output")
        task.manifest_fields["producer"] = {"version": "resolved"}
        return 0

    def consumer(task, log):
        metadata = task.dependency_metadata("producer:build")
        task.outputs[0].write_text(metadata["producer"]["version"])
        metadata["producer"]["version"] = "changed"
        return 0

    parent = _task(tmp_path, producer, "producer")
    child = _task(tmp_path, consumer, "consumer", deps=[parent.id], cache_policy="never")
    _run(tmp_path, [child, parent])
    results = _run(tmp_path, [child, replace(parent)])
    assert results[0].status == "skipped"
    assert results[0].metadata["producer"]["version"] == "resolved"
    assert child.outputs[0].read_text() == "resolved"
    with pytest.raises(SmartBuildError, match="no dependency"):
        TaskExecution(child).dependency_metadata("unrelated:build")


def test_changed_input_during_execution_is_not_cached(tmp_path):
    source = tmp_path / "source"
    source.write_text("before")

    def executor(task, log):
        task.outputs[0].write_text("output")
        source.write_text("after")
        return 0

    task = _task(tmp_path, executor, inputs=[source])
    assert _run(tmp_path, [task])[0].status == "success"
    assert not Cache(tmp_path / "stamps").stamp_path(task).exists()


def test_linked_input_content_changes_signature(tmp_path):
    referent = tmp_path / "real"
    referent.write_text("one")
    directory = tmp_path / "input"
    directory.mkdir()
    link = directory / "link"
    link.symlink_to(referent)
    task = _task(tmp_path, None, inputs=[directory, link])
    cache = Cache(tmp_path / "stamps")
    previous = cache.signature(task)
    referent.write_text("two")
    assert cache.signature(task) != previous


def test_cyclic_input_links_raise_actionable_error(tmp_path):
    directory = tmp_path / "input"
    directory.mkdir()
    (directory / "parent").symlink_to(directory)
    with pytest.raises(SmartBuildError, match="cyclic input link"):
        input_record(directory)
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.symlink_to(b)
    b.symlink_to(a)
    with pytest.raises(SmartBuildError, match="cannot resolve input"):
        input_record(a)


def test_dangling_input_link_records_absent_referent(tmp_path):
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "absent")
    record = input_record(link)
    assert record["exists"]
    assert not record["referent"]["exists"]


def test_recipe_and_implementation_changes_invalidate_signature(tmp_path):
    def factory(value):
        def executor(task, log):
            task.outputs[0].write_text(value)
            return 0
        return executor

    helper = tmp_path / "helper.py"
    helper.write_text("VERSION = 1\n")
    task = _task(tmp_path, factory("one"), implementation_inputs=[helper])
    cache = Cache(tmp_path / "stamps")
    original = cache.signature(task)
    assert cache.signature(replace(task, executor=factory("two"))) != original
    assert cache.signature(replace(task, recipe_version="2")) != original
    assert cache.signature(replace(task, cache_extra={"toolchain": "new"})) != original
    helper.write_text("VERSION = 2\n")
    assert cache.signature(task) != original


def test_raw_checksum_is_distinct_from_legacy_filesystem_hash(tmp_path):
    path = tmp_path / "file"
    path.write_bytes(b"hello")
    record = path_record(path)
    raw = hashlib.sha256(b"hello").hexdigest()
    assert record["content_sha256"] == content_sha256(path) == raw
    assert record["sha256"] == record["fingerprint"] == sha256_path(path)
    assert record["sha256"] != raw
    before = record["sha256"]
    path.chmod(0o755)
    assert content_sha256(path) == raw
    assert sha256_path(path) != before


def test_manifest_is_generic_and_protects_reserved_sections(tmp_path):
    def executor(task, log):
        task.outputs[0].write_text("artifact")
        task.manifest_fields["custom"] = {"checked": True}
        return 0

    task = _task(tmp_path, executor)
    results = _run(tmp_path, [task])
    manifest = tmp_path / "manifest.json"
    write_manifest(manifest, {}, [task], task.outputs, {}, results=results,
                   extra_sections=task_manifest_sections([task], results))
    data = json.loads(manifest.read_text())
    assert data["extensions"]["custom"][task.id] == {"checked": True}
    assert data["tasks"][0]["manifest_fields"]["custom"]["checked"]
    assert data["content_checksums"][str(task.outputs[0])] == content_sha256(task.outputs[0])
    before = manifest.read_bytes()
    with pytest.raises(SmartBuildError, match="reserved"):
        write_manifest(manifest, {}, [], [], {}, extra_sections={"tasks": []})
    assert manifest.read_bytes() == before


def test_output_ownership_and_root_escape_rejected(tmp_path):
    task = _task(tmp_path, None)
    duplicate = replace(task, id="other:build", log_path=tmp_path / "other.log")
    with pytest.raises(SmartBuildError, match="multiple task owners"):
        TaskGraph([task, duplicate]).validate_outputs(tmp_path)
    with pytest.raises(SmartBuildError, match="outside"):
        TaskGraph([replace(task, outputs=[tmp_path.parent / "outside"])]).validate_outputs(tmp_path)
    with pytest.raises(SmartBuildError, match="outside"):
        TaskGraph([replace(task, log_path=tmp_path.parent / "outside.log")]).validate_outputs(tmp_path)
    assert TaskGraph([task]).artifact(task.id).path == task.outputs[0]


def test_task_cannot_use_its_log_as_an_output(tmp_path):
    task = _task(tmp_path, None)
    with pytest.raises(SmartBuildError, match="shares its output and log"):
        TaskGraph([replace(task, outputs=[task.log_path])]).validate_outputs(tmp_path)


def test_cyclic_output_links_are_reported_as_task_errors(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.symlink_to(b)
    b.symlink_to(a)
    task = _task(tmp_path, None)
    with pytest.raises(SmartBuildError, match="cannot resolve task"):
        TaskGraph([replace(task, outputs=[a])]).validate_outputs(tmp_path)


def test_engine_imports_only_stdlib_engine_and_errors():
    engine = Path(__file__).resolve().parents[1] / "src" / "smart_build" / "engine"
    modules = {path.stem for path in engine.glob("*.py")}
    for path in engine.glob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert node.level <= 2, (path, node.module)
                if node.level == 2:
                    assert node.module == "errors", (path, node.module)
                elif node.level == 1:
                    assert (node.module or "").split(".")[0] in modules, (path, node.module)
                elif node.level == 0:
                    assert (node.module or "").split(".")[0] in sys.stdlib_module_names, (path, node.module)
            elif isinstance(node, ast.Import):
                assert all(alias.name.split(".")[0] in sys.stdlib_module_names for alias in node.names), path


def test_dependency_metadata_changes_invalidate_downstream_cache(tmp_path):
    state = {"version": "one"}

    def producer(task, log):
        task.outputs[0].write_text("unchanged bytes")
        task.manifest_fields["version"] = state["version"]
        return 0

    def consumer(task, log):
        task.outputs[0].write_text(task.dependency_metadata("producer:build")["version"])
        return 0

    parent = _task(tmp_path, producer, "producer", cache_policy="never")
    child = _task(tmp_path, consumer, "consumer", deps=[parent.id], inputs=parent.outputs)
    _run(tmp_path, [parent, child])
    assert _run(tmp_path, [parent, child])[-1].status == "skipped"
    state["version"] = "two"
    assert _run(tmp_path, [parent, child])[-1].status == "success"
    assert child.outputs[0].read_text() == "two"


def test_deleted_link_output_referent_invalidates_cache(tmp_path):
    referent = tmp_path / "referent"
    referent.write_text("data")

    def executor(task, log):
        task.outputs[0].symlink_to(referent)
        return 0

    task = _task(tmp_path, executor)
    _run(tmp_path, [task])
    assert Cache(tmp_path / "stamps").is_hit(task)
    referent.unlink()
    assert not Cache(tmp_path / "stamps").is_hit(task)


def test_missing_outputs_never_publish_success_stamp(tmp_path):
    def executor(task, log):
        return 0

    task = _task(tmp_path, executor)
    with pytest.raises(SmartBuildError, match="expected outputs"):
        _run(tmp_path, [task])
    cache = Cache(tmp_path / "stamps")
    cache.write(task)
    assert not cache.stamp_path(task).exists()


def test_graph_rejects_duplicate_missing_and_cyclic_ids(tmp_path):
    task = _task(tmp_path, None)
    with pytest.raises(SmartBuildError, match="duplicate task id"):
        TaskGraph([task, task])
    with pytest.raises(SmartBuildError, match="missing task dependencies"):
        TaskGraph([replace(task, deps=["missing:build"])]).topological_order()
    with pytest.raises(SmartBuildError, match="cycle detected"):
        TaskGraph([replace(task, deps=[task.id])]).topological_order()


def test_atomic_publication_preserves_previous_record_on_failure(tmp_path, monkeypatch):
    from smart_build.engine.atomic import write_json_atomic

    path = tmp_path / "record.json"
    write_json_atomic(path, {"old": True})
    previous = path.read_bytes()

    def failed_replace(self, target):
        raise OSError("injected replace failure")

    monkeypatch.setattr(Path, "replace", failed_replace)
    with pytest.raises(OSError, match="replace failure"):
        write_json_atomic(path, {"new": True})
    assert path.read_bytes() == previous
    assert list(tmp_path.iterdir()) == [path]


def test_executor_default_arguments_invalidate_signature(tmp_path):
    def factory(value="one"):
        def executor(task, log):
            task.outputs[0].write_text(value)
            return 0
        return executor

    default_task = _task(tmp_path, factory())
    changed = _task(tmp_path, factory("two"))
    cache = Cache(tmp_path / "stamps")
    assert cache.signature(changed) != cache.signature(default_task)
    assert _run(tmp_path, [default_task])[0].status == "success"
    assert _run(tmp_path, [changed])[0].status == "success"
    assert changed.outputs[0].read_text() == "two"


def test_nested_output_symlink_referent_changes_invalidate_cache(tmp_path):
    referent = tmp_path / "referent"
    referent.write_text("data")

    def executor(task, log):
        output = task.outputs[0]
        output.mkdir()
        (output / "link").symlink_to(referent)
        return 0

    task = _task(tmp_path, executor)
    cache = Cache(tmp_path / "stamps")
    _run(tmp_path, [task])
    assert cache.is_hit(task)
    referent.write_text("tampered")
    assert not cache.is_hit(task)


def test_run_provenance_does_not_invalidate_dependency_cache(tmp_path):
    state = {"reused": False}

    def producer(task, log):
        task.outputs[0].write_text("artifact")
        task.manifest_fields["source"] = {"reused": state["reused"], "version": "1.0"}
        return 0

    def consumer(task, log):
        metadata = task.dependency_metadata("producer:build")
        task.outputs[0].write_text(metadata["source"]["version"])
        return 0

    parent = _task(tmp_path, producer, "producer", cache_policy="never", provenance_fields=("source.reused",))
    child = _task(tmp_path, consumer, "consumer", deps=[parent.id])
    _run(tmp_path, [parent, child])
    state["reused"] = True
    results = _run(tmp_path, [parent, child])
    assert results[-1].status == "skipped"
    assert child.outputs[0].read_text() == "1.0"


def test_task_cache_metadata_drops_only_declared_provenance(tmp_path):
    task = _task(tmp_path, None, provenance_fields=("source.reused", "nested.missing"))
    metadata = {"source": {"reused": True, "version": "1.0"}, "checksum": "abc"}
    assert task.cache_metadata(metadata) == {
        "source": {"version": "1.0"},
        "checksum": "abc",
    }


def test_fingerprint_including_arches_module_invalidates_on_arch_table_change(tmp_path):
    helper = tmp_path / "arches.py"
    helper.write_text("CMAKE_PROCESSOR = 'aarch64'\n")

    def executor(task, log):
        return 0

    task = _task(tmp_path, executor, implementation_inputs=[helper])
    cache = Cache(tmp_path / "stamps")
    original = cache.signature(task)
    helper.write_text("CMAKE_PROCESSOR = 'riscv64'\n")
    assert cache.signature(task) != original


def test_provenance_switch_keeps_busybox_prepare_cache_hit_like_build(tmp_path):
    """A second build sees source=local instead of download; the cache must hit."""
    state = {"mode": "download", "calls": 0}

    def producer(task, log):
        state["calls"] += 1
        task.outputs[0].write_text("archive")
        task.manifest_fields["busybox"] = {
            "md5": "abc",
            "source": state["mode"],
            "archive_sha256": "sha",
        }
        return 0

    def consumer(task, log):
        task.outputs[0].write_text("prepared")
        return 0

    parent = _task(tmp_path, producer, "busybox", cache_policy="never",
                   provenance_fields=("busybox.source",))
    child = _task(tmp_path, consumer, "prep", deps=[parent.id], inputs=parent.outputs)
    _run(tmp_path, [parent, child])
    state["mode"] = "local"
    results = _run(tmp_path, [parent, child])
    assert results[-1].status == "skipped"
    assert state["calls"] == 2
