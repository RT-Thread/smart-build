import json
from dataclasses import replace

from .engine.tasks import Task, TaskGraph
from .config import RootfsSelection, load_machine_config, resolve_rootfs_selection, use_configuration, workspace_config_path
from .build_context import BuildContext
from .package_resolver import current_package_selection, use_package_selection
from .errors import SmartBuildError
from .machines import Machine, load_machine
from .paths import board_defconfig_path, validate_safe_name
from .progress import report_items, report_phase
from .domains.sdcard import SDCARD_IMAGE_TASK_ID
from . import registrations


SDCARD_IMAGE_OUTPUT_SUFFIXES = ("", ".gz", ".sha256", ".manifest.txt")
TARGET_PROVIDERS = {}


def register_target(name, provider):
    if not isinstance(name, str) or not name.replace("-", "_").isidentifier() or name in TARGET_PROVIDERS or name in {
        "all", "kernel", "rootfs", "minirootfs", "full-rootfs", "busybox-rootfs", "qemu-script", "sdcard",
        "devicetree",
    } or ":" in name or not name:
        raise SmartBuildError("CONFIG", f"duplicate or invalid target provider: {name}")
    if not callable(provider):
        raise SmartBuildError("CONFIG", f"target provider is not callable: {name}")
    TARGET_PROVIDERS[name] = provider


def validate_target(target):
    registrations.load_registrations(registrations.TARGET_PROVIDER_MODULES)
    if target not in TARGET_PROVIDERS:
        _target_task_ids(target)


def create_default_plan(
    machine,
    paths,
    resolve_real=False,
    toolchain=None,
    real_minirootfs=False,
    real_busybox_rootfs=False,
    real_qemu_script=False,
    real_sdcard_image=False,
    force_minirootfs_image=False,
    jobs=None,
    rootfs_selection=None,
    verbose=False,
    include_kernel=True,
    include_image=True,
    include_qemu=True,
    include_sdcard=True,
    include_rootfs=True,
):
    # Keep the low-level planner compatible with callers that pass only a name;
    # target selection resolves full board metadata before reaching this path.
    machine_metadata = machine
    supports_qemu = not isinstance(machine_metadata, Machine) or _machine_supports_qemu(
        machine_metadata
    )
    rootfs_disabled = rootfs_selection is not None and rootfs_selection.rootfs == "none"
    rootfs_task_ids = _rootfs_task_ids(rootfs_selection)
    if force_minirootfs_image:
        rootfs_task_ids = ("minirootfs:image",)
    include_package_rootfs = include_rootfs and not rootfs_disabled and (
        real_minirootfs or "minirootfs:image" in rootfs_task_ids or "rootfs:image" in rootfs_task_ids
    )
    include_busybox_rootfs = include_rootfs and not rootfs_disabled and (
        real_busybox_rootfs or "busybox-rootfs:image" in rootfs_task_ids
    )
    if resolve_real and toolchain is None:
        from .domains.toolchain import resolve_toolchain

        toolchain = resolve_toolchain(machine=machine_metadata)
    config_task = _config_load_task(paths) if resolve_real else _placeholder_task(
        "config:load",
        "config",
        "load",
        [],
        [paths.machine_dir / "config.json"],
        [],
        paths,
    )
    toolchain_task = _toolchain_check_task(
        paths,
        toolchain=toolchain,
        machine=machine_metadata,
    ) if resolve_real else _placeholder_task(
        "toolchain:check",
        "toolchain",
        "check",
        [],
        [paths.staging_dir / "host" / "toolchain.ok"],
        ["config:load"],
        paths,
    )
    rt_thread_task = None
    if resolve_real and include_kernel:
        from .domains.kernel import kernel_tasks
        from .domains.sources import rt_thread_source_task

        report_phase("analyzing kernel")
        rt_thread_task = rt_thread_source_task(paths)
        kernel_plan_tasks = kernel_tasks(paths, toolchain=toolchain, verbose=verbose)
    elif include_kernel:
        rt_thread_task = _placeholder_task(
            "source:rt-thread",
            "source",
            "rt-thread",
            [],
            [paths.stamps_dir / "sources" / "rt-thread.ok"],
            ["config:load"],
            paths,
            run_class="fetch",
        )
        kernel_package_task = _placeholder_task(
            "kernel:packages:update",
            "kernel",
            "packages-update",
            [],
            [paths.stamps_dir / "kernel-packages.ok"],
            ["toolchain:check", "source:rt-thread"],
            paths,
            run_class="serial",
        )
        kernel_task = _placeholder_task(
            "kernel:build",
            "kernel",
            "build",
            [],
            [paths.images_dir / "rtthread.bin"],
            ["kernel:packages:update"],
            paths,
            run_class="build",
        )
        kernel_plan_tasks = [kernel_package_task, kernel_task]
    else:
        kernel_plan_tasks = []

    tree_tasks = []
    if include_kernel and isinstance(machine_metadata, Machine) and machine_metadata.devicetree_source is not None:
        if resolve_real:
            from .domains.devicetree import devicetree_task

            report_phase("analyzing device tree")
            tree_tasks = [devicetree_task(paths, machine_metadata)]
        else:
            tree_tasks = [_placeholder_task(
                "devicetree:build",
                "devicetree",
                "build",
                [],
                [paths.images_dir / "devicetree.dtb"],
                ["config:load"],
                paths,
            )]
        if kernel_plan_tasks:
            kernel_plan_tasks[-1] = replace(
                kernel_plan_tasks[-1],
                deps=(*kernel_plan_tasks[-1].deps, "devicetree:build"),
            )

    minirootfs_tasks = (
        _minirootfs_tasks(paths, toolchain, selection=rootfs_selection, force_minirootfs=force_minirootfs_image)
        if resolve_real and real_minirootfs and include_package_rootfs
        else []
    )
    busybox_tasks = (
        _busybox_rootfs_tasks(paths, toolchain, jobs=jobs, selection=rootfs_selection)
        if resolve_real and real_busybox_rootfs and include_busybox_rootfs
        else []
    )
    package_graph = TaskGraph(minirootfs_tasks)
    rootfs_task = None if not include_package_rootfs else package_graph.by_id["rootfs:stage"] if minirootfs_tasks else _placeholder_task(
        "rootfs:stage",
        "rootfs",
        "stage",
        [],
        [paths.staging_dir / "rootfs-minimal", paths.staging_dir / "rootfs-minimal.manifest.json"],
        ["toolchain:check"],
        paths,
        run_class="serial",
    )
    package_rootfs_task_id = _package_rootfs_image_task_id(rootfs_selection, force_minirootfs_image)
    package_rootfs_output = _package_rootfs_image_output(paths, rootfs_selection, force_minirootfs_image)
    package_rootfs_task = None if not include_package_rootfs else package_graph.by_id[package_rootfs_task_id] if minirootfs_tasks else _placeholder_task(
        package_rootfs_task_id,
        "rootfs",
        "image",
        [],
        [package_rootfs_output],
        ["rootfs:stage"],
        paths,
        run_class="serial",
    )
    busybox_plan_tasks = [] if not include_busybox_rootfs else busybox_tasks if busybox_tasks else [
        _placeholder_task(
            "busybox-rootfs:image",
            "rootfs",
            "image",
            [],
            [paths.images_dir / "busybox-rootfs.img"],
            _busybox_placeholder_deps(include_package_rootfs),
            paths,
            run_class="serial",
        )
    ]

    if not include_qemu or not supports_qemu:
        qemu_task = None
    elif resolve_real and real_qemu_script:
        from .domains.qemu import qemu_script_task

        qemu_task = qemu_script_task(paths)
        if rootfs_selection is not None and not rootfs_disabled:
            qemu_task = replace(qemu_task, deps=tuple(dict.fromkeys((
                *qemu_task.deps, *_qemu_placeholder_deps(rootfs_task_ids)
            ))))
        elif rootfs_disabled:
            qemu_task = replace(qemu_task, deps=tuple(dict.fromkeys(("kernel:build", *qemu_task.deps))))
    else:
        qemu_task = _placeholder_task(
            "qemu-script:generate",
            "deploy",
            "qemu-script",
            [],
            [paths.machine_dir / "run_qemu_nographic.sh"],
            _qemu_placeholder_deps(rootfs_task_ids),
            paths,
            run_class="serial",
        )

    image_task = _image_assemble_task(paths, rootfs_task_ids=rootfs_task_ids) if resolve_real else _placeholder_task(
        "image:assemble",
        "image",
        "assemble",
        [],
        [paths.staging_dir / "image-assemble.ok"],
        ("kernel:build", *rootfs_task_ids),
        paths,
        run_class="serial",
    )

    sdcard_task = _sdcard_image_task(
        machine_metadata,
        paths,
        rootfs_task_ids=rootfs_task_ids,
        resolve_real=resolve_real and real_sdcard_image,
    ) if include_sdcard else None

    return [
        config_task,
        toolchain_task,
        *([rt_thread_task] if rt_thread_task is not None else []),
        *tree_tasks,
        *kernel_plan_tasks,
        *[task for task in minirootfs_tasks if task.id not in {"rootfs:stage", package_rootfs_task_id}],
        *([rootfs_task] if rootfs_task is not None else []),
        *([package_rootfs_task] if package_rootfs_task is not None else []),
        *busybox_plan_tasks,
        *([] if rootfs_disabled or not include_image else [image_task]),
        *([qemu_task] if qemu_task is not None else []),
        *([sdcard_task] if sdcard_task is not None else []),
    ]


def tasks_for_target(
    target,
    machine,
    paths,
    resolve_real=False,
    toolchain=None,
    jobs=None,
    verbose=False,
):
    with use_configuration(paths.root, paths.machine) as config:
        return _tasks_for_target(target, machine, paths, resolve_real, toolchain, jobs, verbose, config)


def _tasks_for_target(target, machine, paths, resolve_real, toolchain, jobs, verbose, config):
    registrations.load_registrations(registrations.TARGET_PROVIDER_MODULES)
    report_phase("resolving configuration")
    machine_metadata = machine if isinstance(machine, Machine) else load_machine(paths.root, machine)
    if target == "devicetree":
        if resolve_real:
            from .domains.devicetree import devicetree_task

            tasks = [devicetree_task(paths, machine_metadata)]
        else:
            tasks = [_placeholder_task(
                "devicetree:build", "devicetree", "build", [],
                [paths.images_dir / "devicetree.dtb"], [], paths,
            )]
        graph = TaskGraph(tasks)
        graph.validate_outputs(paths.machine_dir)
        return graph.topological_order()
    if target in TARGET_PROVIDERS:
        context = BuildContext(machine_metadata, paths, config, toolchain, resolve_real, jobs, verbose)
        tasks = list(TARGET_PROVIDERS[target](context))
        graph = TaskGraph(tasks)
        graph.validate_outputs(paths.machine_dir)
        return graph.topological_order()
    _target_task_ids(target)
    if target == "qemu-script" and not _machine_supports_qemu(machine_metadata):
        raise SmartBuildError(
            "CONFIG",
            f"machine {paths.machine} {_qemu_support_problem(machine_metadata)}; "
            "qemu-script is unavailable",
        )
    if target == "sdcard" and not _machine_supports_sdcard_image(machine_metadata):
        raise SmartBuildError(
            "CONFIG",
            f"machine {paths.machine} does not provide an sdcard image layout; sdcard is unavailable",
        )
    rootfs_selection = _rootfs_selection_for_target(target, paths)
    if not (
        target == "all"
        and rootfs_selection is not None
        and rootfs_selection.rootfs == "none"
        and not _machine_supports_qemu(machine_metadata)
    ):
        _reject_disabled_rootfs_target(target, paths, selection=rootfs_selection)
    _reject_unsupported_package_target(target, paths, selection=rootfs_selection)
    rootfs_task_ids = _rootfs_task_ids(rootfs_selection)
    if target == "minirootfs":
        rootfs_task_ids = ("minirootfs:image",)
    resolved_toolchain = toolchain
    if resolve_real and resolved_toolchain is None:
        from .domains.toolchain import resolve_toolchain

        resolved_toolchain = resolve_toolchain(machine=machine)
    graph = TaskGraph(
        create_default_plan(
            machine_metadata,
            paths,
            resolve_real=resolve_real,
            toolchain=resolved_toolchain,
            real_minirootfs=target == "minirootfs"
            or (
                target in {"all", "rootfs", "full-rootfs", "qemu-script", "sdcard"}
                and rootfs_selection is not None
                and {"minirootfs:image", "rootfs:image"}.intersection(rootfs_task_ids)
            ),
            real_busybox_rootfs=target == "busybox-rootfs"
            or (
                target in {"all", "rootfs", "qemu-script", "sdcard"}
                and rootfs_selection is not None
                and "busybox-rootfs:image" in rootfs_task_ids
            ),
            real_qemu_script=_include_qemu_for_target(target, machine_metadata),
            real_sdcard_image=(target in {"sdcard", "all"}),
            force_minirootfs_image=target == "minirootfs",
            jobs=jobs,
            rootfs_selection=rootfs_selection,
            verbose=verbose,
            include_kernel=target in {"all", "kernel", "qemu-script", "sdcard"},
            include_image=target == "all",
            include_qemu=_include_qemu_for_target(target, machine_metadata),
            include_sdcard=target in {"all", "sdcard"},
            include_rootfs=target in {"all", "rootfs", "minirootfs", "full-rootfs", "busybox-rootfs", "qemu-script", "sdcard"},
        )
        + _app_tasks(target, paths, resolve_real=resolve_real, toolchain=resolved_toolchain)
        + _package_tasks(target, paths, resolve_real=resolve_real, toolchain=resolved_toolchain)
    )
    if any("source:rt-thread" in task.deps for task in graph.tasks) and "source:rt-thread" not in graph.by_id:
        if resolve_real:
            from .domains.sources import rt_thread_source_task

            source = rt_thread_source_task(paths)
        else:
            source = _placeholder_task(
                "source:rt-thread", "source", "rt-thread", [],
                [paths.stamps_dir / "sources" / "rt-thread.ok"], ["config:load"], paths, run_class="fetch",
            )
        graph = TaskGraph([*graph.tasks, source])
    target_ids = _target_task_ids(target, rootfs_selection=rootfs_selection)
    if target.startswith("package:"):
        from .package_metadata import is_host_package_path, package_description_path

        name = _package_name_from_target(target)
        if is_host_package_path(package_description_path(paths.root, name), paths.root):
            target_ids = [
                task.id for task in graph.tasks if _has_ipkg_manifest(task)
                and any(task.manifest_fields.get(key, {}).get("name") == name for key in ("library", "executable"))
            ]
            if not target_ids:
                raise SmartBuildError("PACKAGE", f"host package {name} has no build task")
    if target == "all":
        target_ids = [task_id for task_id in target_ids if task_id in graph.by_id]
        if not target_ids:
            target_ids = ["kernel:build"]
    selected_ids = _dependency_closure(graph, target_ids)
    return [task for task in graph.topological_order() if task.id in selected_ids]


def _machine_supports_qemu(machine):
    # Lazy import: domains/qemu.py imports devicetree, which imports this package
    # boundary indirectly; keep planner importable without the QEMU domain table.
    from .domains.qemu import machine_supports_qemu

    return machine_supports_qemu(machine)


def _qemu_support_problem(machine):
    from .domains.qemu import qemu_support_problem

    return qemu_support_problem(machine)


def _include_qemu_for_target(target, machine):
    """`all` only emits QEMU artifacts for boards where QEMU is the real target.

    A physical board may declare QEMU emulation, but its main build must produce
    hardware images and never depend on the emulator.
    """
    from .domains.qemu import machine_has_optional_qemu

    if target == "qemu-script":
        return True
    if target == "all":
        return not machine_has_optional_qemu(machine)
    return False


def _machine_supports_sdcard_image(machine):
    return bool(getattr(machine, "sdcard_image_type", None))


def _sdcard_image_task(machine, paths, rootfs_task_ids=(), resolve_real=False):
    if not _machine_supports_sdcard_image(machine):
        return None
    from .domains.sdcard import get_sdcard_backend

    backend = get_sdcard_backend(machine.sdcard_image_type)
    rootfs_image = _sdcard_rootfs_image(paths, rootfs_task_ids)
    if resolve_real:
        return backend.create_task(
            paths,
            machine,
            rootfs_image=rootfs_image,
            rootfs_task_ids=rootfs_task_ids,
        )
    basename = backend.image_basename(machine)
    return _placeholder_task(
        SDCARD_IMAGE_TASK_ID,
        "image",
        "sdcard",
        [],
        [paths.images_dir / f"{basename}{suffix}" for suffix in SDCARD_IMAGE_OUTPUT_SUFFIXES],
        ("kernel:build", *rootfs_task_ids),
        paths,
        run_class="serial",
    )


def _sdcard_rootfs_image(paths, rootfs_task_ids):
    for task_id, name in (
        ("busybox-rootfs:image", "busybox-rootfs.img"),
        ("minirootfs:image", "minirootfs.img"),
        ("rootfs:image", "rootfs.img"),
    ):
        if task_id in rootfs_task_ids:
            return paths.images_dir / name
    return None


def _placeholder_task(task_id, domain, action, inputs, outputs, deps, paths, run_class="serial"):
    return Task(
        id=task_id,
        domain=domain,
        action=action,
        inputs=inputs,
        outputs=outputs,
        deps=deps,
        workdir=paths.work_dir / task_id.replace(":", "-"),
        env={"MACHINE": paths.machine},
        run_class=run_class,
        cache_policy="never",
        log_path=paths.logs_dir / f"{task_id.replace(':', '-')}.log",
        executor=_placeholder_executor,
        manifest_fields={"placeholder": True},
        placeholder=True,
    )


def _config_load_task(paths):
    defconfig = board_defconfig_path(paths.root, paths.machine)
    workspace_config = workspace_config_path(paths.root)
    inputs = [defconfig]
    if workspace_config.is_file():
        inputs.append(workspace_config)
    return Task(
        id="config:load",
        domain="config",
        action="load",
        inputs=inputs,
        outputs=[paths.machine_dir / "config.json"],
        deps=[],
        workdir=paths.work_dir / "config-load",
        env={"MACHINE": paths.machine},
        run_class="serial",
        cache_policy="inputs",
        log_path=paths.logs_dir / "config-load.log",
        executor=_config_load_executor,
        cache_extra={"config": load_machine_config(paths.root, paths.machine)},
        manifest_fields={"defconfig": str(defconfig)},
    )


def _config_load_executor(task, log):
    values = dict(task.cache_extra["config"])
    log.write(f"loaded defconfig: {task.inputs[0]}\n")
    task.outputs[0].write_text(
        json.dumps(values, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return 0


def _toolchain_check_task(paths, toolchain=None, machine=None):
    from .domains.toolchain import toolchain_task_fields

    fields = toolchain_task_fields(toolchain if toolchain is not None else machine)
    return Task(
        id="toolchain:check",
        domain="toolchain",
        action="check",
        inputs=[],
        outputs=[paths.staging_dir / "host" / "toolchain.ok"],
        deps=["config:load"],
        workdir=paths.work_dir / "toolchain-check",
        env={"MACHINE": paths.machine, **fields["env"]},
        run_class="serial",
        cache_policy="inputs",
        log_path=paths.logs_dir / "toolchain-check.log",
        executor=_toolchain_check_executor,
        cache_extra=fields["cache_extra"],
        manifest_fields=fields["manifest_fields"],
    )


def _toolchain_check_executor(task, log):
    record = task.manifest_fields.get("toolchain", {})
    log.write(f"toolchain: {record.get('root', '<unknown>')}\n")
    log.write(f"fingerprint: {record.get('fingerprint', '<unknown>')}\n")
    task.outputs[0].write_text(
        json.dumps(record, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return 0


def _image_assemble_task(paths, rootfs_task_ids=None):
    marker = paths.staging_dir / "image-assemble.ok"
    rootfs_task_ids = tuple(rootfs_task_ids or ("minirootfs:image", "busybox-rootfs:image"))
    image_inputs = _image_assemble_inputs(paths, rootfs_task_ids)
    return Task(
        id="image:assemble",
        domain="image",
        action="assemble",
        inputs=[
            paths.images_dir / "rtthread.bin",
            *image_inputs,
        ],
        outputs=[marker],
        deps=("kernel:build", *rootfs_task_ids),
        workdir=paths.work_dir / "image-assemble",
        env={"MACHINE": paths.machine},
        run_class="serial",
        cache_policy="never",
        log_path=paths.logs_dir / "image-assemble.log",
        executor=_image_assemble_executor,
        manifest_fields={
            "image_assemble": {
                "marker": str(marker),
                "kernel": str(paths.images_dir / "rtthread.bin"),
                **_image_assemble_manifest(paths, rootfs_task_ids),
            }
        },
    )


def _image_assemble_inputs(paths, rootfs_task_ids):
    images = []
    if "minirootfs:image" in rootfs_task_ids:
        images.append(paths.images_dir / "minirootfs.img")
    if "rootfs:image" in rootfs_task_ids:
        images.append(paths.images_dir / "rootfs.img")
    if "busybox-rootfs:image" in rootfs_task_ids:
        images.append(paths.images_dir / "busybox-rootfs.img")
    return images


def _image_assemble_manifest(paths, rootfs_task_ids):
    manifest = {}
    if "minirootfs:image" in rootfs_task_ids:
        manifest["minirootfs"] = str(paths.images_dir / "minirootfs.img")
    if "rootfs:image" in rootfs_task_ids:
        manifest["rootfs"] = str(paths.images_dir / "rootfs.img")
    if "busybox-rootfs:image" in rootfs_task_ids:
        manifest["busybox_rootfs"] = str(paths.images_dir / "busybox-rootfs.img")
    return manifest


def _image_assemble_executor(task, log):
    payload = dict(task.manifest_fields["image_assemble"])
    payload["inputs"] = [str(path) for path in task.inputs]
    task.outputs[0].write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    log.write(f"wrote image aggregate marker: {task.outputs[0]}\n")
    return 0


def _placeholder_executor(task, log):
    raise SmartBuildError(
        "BUILD",
        f"task {task.id} is a placeholder for later build domains; use --dry-run",
    )


def _target_task_ids(target, rootfs_selection=None):
    rootfs_task_ids = _rootfs_task_ids(rootfs_selection)
    if target == "all":
        return ["image:assemble", "qemu-script:generate", SDCARD_IMAGE_TASK_ID]
    if target == "kernel":
        return ["kernel:build"]
    if target == "devicetree":
        return ["devicetree:build"]
    if target == "rootfs":
        return list(rootfs_task_ids)
    if target == "minirootfs":
        return ["minirootfs:image"]
    if target == "full-rootfs":
        return ["rootfs:image"]
    if target == "busybox-rootfs":
        return ["busybox-rootfs:image"]
    if target == "qemu-script":
        return ["qemu-script:generate"]
    if target == "sdcard":
        return [SDCARD_IMAGE_TASK_ID]
    if target.startswith("app:") and target != "app:":
        app_name = _app_name_from_target(target)
        return [f"app:{app_name}:build"]
    if target.startswith("package:") and target != "package:":
        package_name = _package_name_from_target(target)
        return [f"ipkg:{package_name}:package"]
    raise SmartBuildError("CONFIG", f"unknown build target: {target}")


def _rootfs_task_ids(rootfs_selection):
    if rootfs_selection is None:
        return ("minirootfs:image", "busybox-rootfs:image")
    if rootfs_selection.rootfs == "none":
        return ()
    if rootfs_selection.rootfs == "basic":
        return ("busybox-rootfs:image",)
    if rootfs_selection.rootfs == "full":
        return ("rootfs:image",)
    return ("minirootfs:image",)


def _qemu_placeholder_deps(rootfs_task_ids):
    deps = ["kernel:build"]
    if "busybox-rootfs:image" in rootfs_task_ids:
        deps.append("busybox-rootfs:image")
    elif "rootfs:image" in rootfs_task_ids:
        deps.append("rootfs:image")
    elif "minirootfs:image" in rootfs_task_ids:
        deps.append("minirootfs:image")
    return deps


def _busybox_placeholder_deps(include_minirootfs):
    return ["rootfs:stage"] if include_minirootfs else ["toolchain:check"]


def _dependency_closure(graph, target_ids):
    selected = set()

    def visit(task_id):
        if task_id not in graph.by_id:
            raise SmartBuildError("CONFIG", f"unknown build target task: {task_id}")
        if task_id in selected:
            return
        selected.add(task_id)
        for dep in graph.by_id[task_id].deps:
            visit(dep)

    for target_id in target_ids:
        visit(target_id)
    return selected


def _rootfs_selection_for_target(target, paths):
    if target == "qemu-script":
        if _machine_defconfig_exists(paths):
            return resolve_rootfs_selection(paths.root, paths.machine)
        return None
    if target in {"all", "minirootfs", "rootfs", "full-rootfs", "busybox-rootfs", "sdcard"}:
        if not _machine_defconfig_exists(paths):
            return None
        return resolve_rootfs_selection(paths.root, paths.machine)
    if target.startswith("package:") and target != "package:":
        if not _machine_defconfig_exists(paths):
            return None
        return RootfsSelection(
            rootfs=load_machine_config(paths.root, paths.machine).get("ROOTFS", "minimal"),
            build_mode=None, profile=None, packages=[],
        )
    return None


def _machine_defconfig_exists(paths):
    defconfig = board_defconfig_path(paths.root, paths.machine)
    return defconfig.exists()


def _reject_disabled_rootfs_target(target, paths, selection=None):
    if target not in {"all", "minirootfs", "rootfs", "busybox-rootfs"}:
        return
    if selection is None:
        return
    if selection.rootfs == "none":
        raise SmartBuildError(
            "CONFIG",
            f"target {target} is not supported for machine={paths.machine}: ROOTFS=none",
        )


def _reject_unsupported_package_target(target, paths, selection=None):
    if not target.startswith("package:") or target == "package:":
        return
    if selection is None:
        return
    if selection.rootfs == "none":
        raise SmartBuildError(
            "CONFIG",
            f"target {target} is not supported for machine={paths.machine}: ROOTFS=none",
        )


def _minirootfs_tasks(paths, toolchain, selection=None, force_minirootfs=False):
    from .domains.app import app_tasks
    from .domains.ipkg import ipkg_tasks
    from .domains.rootfs import rootfs_stage_task

    selection = selection if selection is not None else resolve_rootfs_selection(paths.root, paths.machine)
    if selection.rootfs == "none":
        return []
    if not selection.packages:
        raise SmartBuildError(
            "CONFIG",
            f"target minirootfs has no selected packages for machine={paths.machine}",
        )
    selection_context = selection.package_selection
    with use_package_selection(selection_context):
        apps = app_tasks(paths, toolchain=toolchain)
    app_ipkgs = ipkg_tasks(paths, [task for task in apps if _has_ipkg_manifest(task)])
    app_package_by_dep = {package.deps[0]: package for package in app_ipkgs}
    app_build_tasks = []
    for build_task in apps:
        app_build_tasks.append(build_task)
        package = app_package_by_dep.get(build_task.id)
        if package is not None:
            app_build_tasks.append(package)

    report_phase("creating package tasks")
    with use_package_selection(selection_context):
        package_build_tasks = _resolved_package_tasks(
            paths, _library_or_executable_selected_packages(paths, selection.selected_packages), toolchain,
        )
    packages = [*app_ipkgs, *[task for task in package_build_tasks if task.domain == "ipkg"]]
    busybox_base_tasks = (
        _busybox_rootfs_tasks(paths, toolchain, selection=selection, image=False)
        if selection.rootfs == "full" and not force_minirootfs
        else []
    )
    base_rootfs_task = TaskGraph(busybox_base_tasks).by_id["busybox:stage-rootfs"] if busybox_base_tasks else None
    return [
        *app_build_tasks,
        *package_build_tasks,
        *busybox_base_tasks,
        rootfs_stage_task(paths, packages, toolchain=toolchain, base_rootfs_task=base_rootfs_task),
        _package_rootfs_image_task(paths, selection, force_minirootfs=force_minirootfs),
    ]


def _package_rootfs_image_task(paths, selection, force_minirootfs=False):
    from .domains.image import minirootfs_image_task, rootfs_image_task

    if selection.rootfs == "full" and not force_minirootfs:
        return rootfs_image_task(paths, selection=selection)
    return minirootfs_image_task(paths, selection=selection)


def _package_rootfs_image_task_id(rootfs_selection, force_minirootfs=False):
    if rootfs_selection is not None and rootfs_selection.rootfs == "full" and not force_minirootfs:
        return "rootfs:image"
    return "minirootfs:image"


def _package_rootfs_image_output(paths, rootfs_selection, force_minirootfs=False):
    if rootfs_selection is not None and rootfs_selection.rootfs == "full" and not force_minirootfs:
        return paths.images_dir / "rootfs.img"
    return paths.images_dir / "minirootfs.img"


def _busybox_rootfs_tasks(paths, toolchain, jobs=None, selection=None, image=True):
    from .domains.busybox import busybox_rootfs_tasks

    tasks = busybox_rootfs_tasks(paths, toolchain=toolchain, jobs=jobs, selection=selection)
    return tasks if image else [task for task in tasks if task.id != "busybox-rootfs:image"]


def _app_tasks(target, paths, resolve_real=False, toolchain=None):
    if not target.startswith("app:") or target == "app:":
        return []
    app_name = _app_name_from_target(target)
    if resolve_real:
        from .domains.app import app_task

        return [app_task(paths, app_name, toolchain=toolchain)]
    task_id = f"app:{app_name}:build"
    return [
        _placeholder_task(
            task_id,
            "app",
            "build",
            [],
            [paths.staging_dir / "apps" / app_name],
            ["toolchain:check"],
            paths,
            run_class="build",
        )
    ]


def _package_tasks(target, paths, resolve_real=False, toolchain=None):
    if not target.startswith("package:") or target == "package:":
        return []
    package_name = _package_name_from_target(target)
    from .package_resolver import resolve_package_selection

    report_phase("creating package tasks")
    selection = resolve_package_selection(paths.root, [package_name], _package_config_values(paths))
    with use_package_selection(selection):
        return _resolved_package_tasks(paths, selection.packages, toolchain, preview=not resolve_real)


def _package_config_values(paths):
    defconfig = board_defconfig_path(paths.root, paths.machine)
    return load_machine_config(paths.root, paths.machine) if defconfig.is_file() else {}


def _resolved_package_tasks(paths, selected_packages, toolchain, preview=False):
    from .domains.ipkg import ipkg_tasks
    from .domains.package import package_task
    from .package_metadata import is_host_package_path

    selected = list(reversed(tuple(selected_packages)))
    package_names = {package.name for package in selected}
    selection = current_package_selection()
    providers = selection.providers if selection is not None else {}
    tasks = []
    total = len(selected)
    for index, package in enumerate(selected, start=1):
        report_items("tasks", index, total, package.name)
        prefix_package_names = selection.dependency_closure(package.name) if selection is not None else _package_dependency_closure(package, selected_packages)
        build_task = package_task(
            paths,
            package.name,
            toolchain=toolchain,
            prefix_package_names=prefix_package_names,
            preview=preview,
        )
        build_tasks = build_task if isinstance(build_task, list) else [build_task]
        host_names = {
            item.name
            for item in selected
            if is_host_package_path(item.metadata.path, paths.root)
        }
        dependency_ids = _package_dependency_task_ids(
            package, package_names, providers, host_names
        )
        build_tasks = [replace(task, deps=tuple(dict.fromkeys((*task.deps, *dependency_ids)))) if _has_ipkg_manifest(task) else task for task in build_tasks]
        package_inputs = [task for task in build_tasks if _has_ipkg_manifest(task)]
        if is_host_package_path(package.metadata.path, paths.root):
            tasks.extend(build_tasks)
        else:
            packages = [
                _placeholder_task(
                    f"ipkg:{package.name}:package", "ipkg", "package", task.outputs,
                    [paths.packages_dir / f"{package.name}.ipk"], [task.id], paths,
                ) for task in package_inputs
            ] if preview else ipkg_tasks(paths, package_inputs)
            tasks.extend([*build_tasks, *packages])
    by_id = {task.id: task for task in tasks}
    result = []
    for task in tasks:
        refs = []
        if _has_ipkg_manifest(task):
            for dep in task.deps:
                dependency = by_id.get(dep)
                if dependency is not None:
                    path = dependency.inputs[0] if dependency.domain == "ipkg" else dependency.outputs[0]
                    refs.append(path)
        result.append(replace(task, inputs=tuple(dict.fromkeys((*task.inputs, *refs)))))
    return result


def _library_or_executable_selected_packages(paths, selected_packages):
    from .descriptions import load_description
    from .package_metadata import package_description_path

    result = []
    total = len(selected_packages)
    for index, package in enumerate(selected_packages, start=1):
        report_items("packages", index, total, package.name)
        description = load_description(package_description_path(paths.root, package.name))
        if description.data.get("type") in {"library", "executable"}:
            result.append(package)
    return result


def _package_dependency_ipkg_ids(package, package_names, providers, host_names=()):
    return _package_dependency_task_ids(package, package_names, providers, host_names)


def _package_dependency_task_ids(package, package_names, providers, host_names=()):
    deps = []
    for raw_dependency in getattr(package, "dependencies", (
        *getattr(package.metadata, "host_depends", ()),
        *package.metadata.depends,
        *package.metadata.selects,
    )):
        dependency = raw_dependency if raw_dependency in package_names else providers.get(raw_dependency)
        if dependency is None or dependency == package.name:
            continue
        if dependency in host_names:
            task_id = f"package:{dependency}:build"
        else:
            task_id = f"ipkg:{dependency}:package"
        if task_id not in deps:
            deps.append(task_id)
    return deps


def _package_dependency_closure(package, selected_packages):
    selected_by_name = {item.name: item for item in selected_packages}
    providers = {
        provided: item.name
        for item in selected_packages
        for provided in item.metadata.provides
    }
    result = []
    visited = set()

    def visit(raw_name):
        name = raw_name if raw_name in selected_by_name else providers.get(raw_name)
        if name is None or name == package.name or name in visited:
            return
        visited.add(name)
        result.append(name)
        dependency = selected_by_name[name].metadata
        for child in (
            *dependency.depends,
            *getattr(dependency, "host_depends", ()),
            *dependency.selects,
        ):
            visit(child)

    metadata = package.metadata
    for dependency in (
        *getattr(metadata, "host_depends", ()),
        *metadata.depends,
        *metadata.selects,
    ):
        visit(dependency)
    return tuple(result)


def _has_ipkg_manifest(task):
    return any(key in task.manifest_fields for key in ("app", "library", "executable")) and (
        "name" in task.manifest_fields.get("app", {})
        or "name" in task.manifest_fields.get("library", {})
        or "name" in task.manifest_fields.get("executable", {})
    )


def _app_name_from_target(target):
    raw_name = target.split(":", 1)[1]
    try:
        return validate_safe_name(raw_name, "app")
    except SmartBuildError as exc:
        raise SmartBuildError("CONFIG", f"invalid app target {target}: {exc}") from exc


def _package_name_from_target(target):
    raw_name = target.split(":", 1)[1]
    try:
        return validate_safe_name(raw_name, "package")
    except SmartBuildError as exc:
        raise SmartBuildError("CONFIG", f"invalid package target {target}: {exc}") from exc
