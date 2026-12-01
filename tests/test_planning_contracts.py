import io
import json
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from smart_build import cli, config, package_backends, planner, registrations
from smart_build.domains import app, kernel, package
from smart_build.domains.busybox import busybox_fetch_task
from smart_build.domains.toolchain import Toolchain
from smart_build.engine.tasks import Task, TaskGraph
from smart_build.errors import SmartBuildError
from smart_build.machines import Machine, load_machine
from smart_build.package_resolver import resolve_package_selection, use_package_selection
from smart_build.paths import BuildPaths


ROOT = Path(__file__).resolve().parents[1]


def _package(root, name, **fields):
    directory = root / "packages" / name
    directory.mkdir(parents=True)
    values = {"schema_version": 1, "kind": "package", "name": name,
              "version": "1.0", "type": "library", **fields}
    (directory / "package.yaml").write_text(json.dumps(values))


def _machine(root):
    board = root / "boards" / "test-machine"
    board.mkdir(parents=True)
    (board / "defconfig").write_text('MACHINE="test-machine"\nROOTFS="full"\nROOTFS_PROFILE="missing"\n')
    return Machine(
        name="test-machine", arch="aarch64", bsp="test", kernel_defconfig=board / "kernel_defconfig",
        toolchain_package="test-gcc", target_triple="aarch64-linux-musleabi",
        prefix="aarch64-linux-musleabi-", loader=None,
        qemu_binary=None, qemu_profile=None, qemu_machine=None, qemu_cpu=None, root=root,
    )


@pytest.mark.parametrize("field", ["depends", "host_depends", "selects"])
def test_missing_dependencies_are_rejected(tmp_path, field):
    _package(tmp_path, "consumer", **{field: ["missing"]})
    with pytest.raises(SmartBuildError, match="dependency not found: missing"):
        resolve_package_selection(tmp_path, ["consumer"], {})


def test_external_capabilities_are_explicit_and_only_target_dependencies(tmp_path):
    _package(tmp_path, "consumer", depends=["libc"])
    selection = resolve_package_selection(tmp_path, ["consumer"], {})
    assert selection.by_name["consumer"].dependencies == ()
    with pytest.raises(SmartBuildError, match="dependency not found: libc"):
        resolve_package_selection(tmp_path, ["consumer"], {}, external_capabilities=())


def test_multiple_capability_providers_require_unambiguous_selection(tmp_path):
    _package(tmp_path, "first", provides=["virtual-lib"])
    _package(tmp_path, "second", provides=["virtual-lib"])
    _package(tmp_path, "consumer", depends=["virtual-lib"])
    with pytest.raises(SmartBuildError, match="ambiguous provider for virtual-lib"):
        resolve_package_selection(tmp_path, ["consumer"], {})
    selection = resolve_package_selection(tmp_path, ["consumer", "second"], {})
    assert selection.providers == {"virtual-lib": "second"}
    assert selection.by_name["consumer"].dependencies == ("second",)
    assert selection.dependency_closure("consumer") == ("second",)
    with pytest.raises(SmartBuildError, match="ambiguous provider"):
        resolve_package_selection(tmp_path, ["consumer", "first", "second"], {})


def test_capability_conflicts_are_rejected(tmp_path):
    _package(tmp_path, "provider", provides=["capability"])
    _package(tmp_path, "other", conflicts=["capability"])
    with pytest.raises(SmartBuildError, match="package conflict"):
        resolve_package_selection(tmp_path, ["provider", "other"], {})


def test_package_cycles_fail_before_task_construction(tmp_path):
    _package(tmp_path, "first", depends=["second"])
    _package(tmp_path, "second", host_depends=["first"])
    with pytest.raises(SmartBuildError, match="dependency cycle"):
        resolve_package_selection(tmp_path, ["first"], {})


def test_configuration_snapshot_is_read_once_and_does_not_leak(tmp_path, monkeypatch):
    _machine(tmp_path)
    original = config.load_defconfig
    reads = []

    def reader(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(config, "load_defconfig", reader)
    with config.use_configuration(tmp_path, "test-machine") as snapshot:
        values = config.load_machine_config(tmp_path, "test-machine")
        values["ROOTFS"] = "tampered"
        with config.use_configuration(tmp_path, "test-machine") as nested:
            assert nested is snapshot
            assert config.load_machine_config(tmp_path, "test-machine")["ROOTFS"] == "full"
        assert len(reads) == 1
    config.load_machine_config(tmp_path, "test-machine")
    assert len(reads) == 2


def test_cli_uses_project_config_from_a_subdirectory(tmp_path, monkeypatch):
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / ".config").write_text('MACHINE="qemu-virt-riscv64"\n')
    child = tmp_path / "nested"
    child.mkdir()
    monkeypatch.chdir(child)
    monkeypatch.setattr(cli, "project_root", lambda: tmp_path)
    args = SimpleNamespace(machine=None, global_machine=None)
    assert cli._selected_machine(args) == "qemu-virt-riscv64"
    args.global_machine = "qemu-vexpress-a9"
    assert cli._selected_machine(args) == "qemu-vexpress-a9"
    args.machine = "qemu-virt-aarch64"
    assert cli._selected_machine(args) == "qemu-virt-aarch64"


def test_invalid_target_is_rejected_before_toolchain_install_prompt(monkeypatch):
    monkeypatch.setattr(cli, "_selected_machine", lambda args: pytest.fail("machine selection reached"))
    with pytest.raises(SmartBuildError, match="unknown build target"):
        cli._run_build(SimpleNamespace(target="unknown"))


def test_single_app_target_does_not_construct_kernel_or_rootfs(tmp_path, monkeypatch):
    machine = _machine(tmp_path)
    paths = BuildPaths.for_machine(machine.name, root=tmp_path)
    toolchain = Toolchain(tmp_path / "toolchain", loader_name=None)
    monkeypatch.setattr(kernel, "kernel_tasks", lambda *args, **kwargs: pytest.fail("unrelated kernel"))
    monkeypatch.setattr(planner, "resolve_rootfs_selection", lambda *args: pytest.fail("unrelated rootfs"))
    task = Task(
        id="app:example:build", domain="app", action="build", outputs=[paths.staging_dir / "apps" / "example"],
        deps=["toolchain:check"], log_path=paths.logs_dir / "example.log",
    )
    monkeypatch.setattr(app, "app_task", lambda *args, **kwargs: task)
    tasks = planner.tasks_for_target("app:example", machine, paths, resolve_real=True, toolchain=toolchain)
    assert [task.id for task in tasks] == ["config:load", "toolchain:check", "app:example:build"]


def test_mock_package_backend_uses_the_same_resolved_dependency_edges(tmp_path):
    machine = _machine(tmp_path)
    paths = BuildPaths.for_machine(machine.name, root=tmp_path)
    calls = []

    def provider(context):
        calls.append((context.name, context.selected.dependencies))
        return Task(
            id=f"package:{context.name}:build", domain="package", action="build",
            outputs=[context.paths.staging_dir / "packages" / context.name], deps=["toolchain:check"],
            workdir=context.paths.work_dir / context.name, log_path=context.paths.logs_dir / f"{context.name}.log",
            manifest_fields={"library": {"name": context.name}}, placeholder=True,
        )

    package_backends.register_package_backend("contract_test", provider, provider)
    try:
        _package(tmp_path, "dependency", build={"contract_test": {}})
        _package(tmp_path, "consumer", build={"contract_test": {}}, depends=["dependency"])
        with pytest.raises(SmartBuildError, match="duplicate"):
            package_backends.register_package_backend("contract_test", provider, provider)
        tasks = planner.tasks_for_target("package:consumer", machine, paths)
        graph = TaskGraph(tasks)
        consumer = graph.by_id["package:consumer:build"]
        assert "ipkg:dependency:package" in consumer.deps
        assert paths.staging_dir / "packages" / "dependency" in consumer.inputs
        assert calls == [("dependency", ()), ("consumer", ("dependency",))]
        assert not any(task.id.startswith("kernel:") for task in tasks)
    finally:
        package_backends.PACKAGE_BACKENDS.pop("contract_test")


def test_mock_target_provider_needs_no_engine_change(tmp_path):
    machine = _machine(tmp_path)
    paths = BuildPaths.for_machine(machine.name, root=tmp_path)

    def provider(context):
        assert context.config.values["ROOTFS"] == "full"
        return [Task(
            id="example:generate", domain="example", action="generate",
            outputs=[context.paths.images_dir / "example.bin"],
            log_path=context.paths.logs_dir / "example.log", placeholder=True,
        )]

    planner.register_target("contract-test", provider)
    try:
        assert planner.tasks_for_target("contract-test", machine, paths)[0].id == "example:generate"
        with pytest.raises(SmartBuildError, match="duplicate"):
            planner.register_target("contract-test", provider)
    finally:
        planner.TARGET_PROVIDERS.pop("contract-test")


def test_existing_family_board_is_data_only(tmp_path):
    name = "contract-board"
    source = ROOT / "boards" / "qemu-virt-aarch64"
    board = tmp_path / "boards" / name
    shutil.copytree(source, board)
    shutil.copytree(ROOT / "toolchains", tmp_path / "toolchains")
    import yaml
    values = yaml.safe_load((board / "board.yaml").read_text())
    values["name"] = name
    (board / "board.yaml").write_text(yaml.safe_dump(values))
    (board / "defconfig").write_text(f'MACHINE="{name}"\nROOTFS="none"\n')
    machine = load_machine(tmp_path, name)
    tasks = planner.tasks_for_target("kernel", machine, BuildPaths.for_machine(name, root=tmp_path))
    assert tasks[-1].id == "kernel:build"


def test_package_preview_and_execution_have_identical_topology(tmp_path, monkeypatch):
    machine = _machine(tmp_path)
    paths = BuildPaths.for_machine(machine.name, root=tmp_path)
    shutil.copytree(ROOT / "packages" / "hello", tmp_path / "packages" / "hello")
    shutil.copytree(ROOT / "apps" / "hello", tmp_path / "apps" / "hello")
    toolchain = Toolchain(tmp_path / "toolchain", loader_name=None)
    monkeypatch.setattr(package, "resolve_host_tool", lambda name: "/mock/cmake")
    preview = planner.tasks_for_target("package:hello", machine, paths)
    real = planner.tasks_for_target("package:hello", machine, paths, resolve_real=True, toolchain=toolchain)
    shape = lambda tasks: [(task.id, task.deps, task.outputs) for task in tasks]
    assert shape(preview) == shape(real)
    assert preview[-2].id == "package:hello:target-build"


def test_ament_toolchain_change_changes_cache_identity(tmp_path, monkeypatch):
    _package(tmp_path, "example", source={"type": "archive", "url": "https://example.invalid/src.tar.gz",
             "archive": "src.tar.gz", "sha256": "ab" * 32},
             build={"ament_cmake": {"outputs": ["/usr/lib"]}})
    paths = BuildPaths.for_machine("test-machine", root=tmp_path)
    old = Toolchain(tmp_path / "toolchain-one", loader_name=None, gcc_version="1")
    new = replace(old, root=tmp_path / "toolchain-two", gcc_version="2")
    one = package.package_task(paths, "example", toolchain=old)[-1]
    two = package.package_task(paths, "example", toolchain=new)[-1]
    assert one.cache_extra["toolchain"] != two.cache_extra["toolchain"]
    assert one.command_hash() != two.command_hash()


def test_busybox_fetch_publishes_machine_marker_for_shared_archive(tmp_path):
    import hashlib
    paths = BuildPaths.for_machine("test-machine", root=tmp_path)
    archive = tmp_path / "downloads" / "busybox-1.35.0.tar.bz2"
    archive.parent.mkdir()
    archive.write_bytes(b"test archive")
    task = busybox_fetch_task(paths, md5=hashlib.md5(b"test archive").hexdigest(), allow_network=False)
    TaskGraph([task]).validate_outputs(paths.machine_dir)
    assert task.executor(task, io.StringIO()) == 0
    assert json.loads(task.outputs[0].read_text())["source"] == "local"


def test_toolchain_fingerprint_includes_link_referents_and_binutils(tmp_path):
    toolchain = Toolchain(tmp_path / "toolchain", loader_name=None)
    toolchain.bin_dir.mkdir(parents=True)
    real = toolchain.bin_dir / "real-gcc"
    real.write_text("compiler one")
    toolchain.gcc.symlink_to(real)
    before = toolchain.manifest_record()
    real.write_text("compiler two")
    after = toolchain.manifest_record()
    assert before["checksums"]["gcc"] == after["checksums"]["gcc"]
    assert before["content_checksums"]["gcc"] != after["content_checksums"]["gcc"]
    assert before["fingerprint"] != after["fingerprint"]
    ar = toolchain.bin_dir / f"{toolchain.prefix}ar"
    ar.write_text("archive tool")
    assert toolchain.manifest_record()["fingerprint"] != after["fingerprint"]


def test_standalone_host_package_targets_the_build_not_an_ipkg(tmp_path):
    machine = _machine(tmp_path)
    _package(tmp_path, "host-example", source={"directory": "packages/host/host-example/src"},
             build={"python": {"script": "sbuild.py", "outputs": ["/usr/share/example"]}})
    group = tmp_path / "packages" / "host"
    group.mkdir()
    shutil.move(tmp_path / "packages" / "host-example", group / "host-example")
    paths = BuildPaths.for_machine(machine.name, root=tmp_path)
    tasks = planner.tasks_for_target("package:host-example", machine, paths)
    assert tasks[-1].id == "package:host-example:build"
    assert all(task.domain != "ipkg" for task in tasks)


def test_registration_module_lists_are_explicit_and_in_tree(monkeypatch):
    calls = []
    monkeypatch.setattr(registrations.importlib, "import_module", calls.append)
    registrations.load_registrations(("smart_build.domains.example",))
    assert calls == ["smart_build.domains.example"]
    with pytest.raises(SmartBuildError, match="in-tree domain module"):
        registrations.load_registrations(("external_plugin",))


def test_builtin_package_backends_load_without_external_discovery():
    assert {"native", "python", "cmake", "ament_cmake", "rtthread_scons"} <= set(package_backends.PACKAGE_BACKENDS)
