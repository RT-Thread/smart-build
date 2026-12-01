from dataclasses import replace

from ..engine.tasks import Task
from ..package_backends import package_backend_name
from .package_sources import package_source_task


def describe_package_tasks(context):
    """Describe built-in task topology without probing a compiler or Env."""
    paths, name, description = context.paths, context.name, context.description
    backend = package_backend_name(description)
    package_type = description.data["type"]
    staged = paths.staging_dir / "packages" / name
    workdir = paths.work_dir / "packages" / name
    tasks = []
    deps = ["toolchain:check"]
    if backend == "rtthread_scons":
        marker = paths.stamps_dir / "packages" / f"{name}-env-packages.json"
        fetch = _task(context, "env-packages", [marker], ["toolchain:check", "source:rt-thread"], workdir)
        tasks.append(replace(fetch, run_class="fetch"))
        deps = [fetch.id]
    else:
        source = package_source_task(paths, name, description)
        if source is not None:
            tasks.append(replace(source, executor=None, command=(), placeholder=True))
            deps.append(source.id)
    action = "build"
    if package_type == "executable" and backend in {"native", "python", "cmake"}:
        action = "target-build"
    if backend == "native" and package_type == "executable":
        host = description.data["build"]["host_tool"]
        host_task = _task(context, "host-tool", [workdir / "host" / host["generated_header"]],
                          [task.id for task in tasks], workdir / "host")
        tasks.append(host_task)
        deps.append(host_task.id)
        workdir = workdir / "target"
    task = _task(context, action, [staged], deps, workdir)
    manifest_key = "library" if package_type == "library" else "executable"
    fields = {manifest_key: {
        "name": name, "version": context.selected.version,
        "selected_options": dict(context.selected.options),
        "type": package_type, "staged_dir": str(staged), "build_system": backend,
    }}
    tasks.append(replace(task, manifest_fields=fields))
    return tasks


def _task(context, action, outputs, deps, workdir):
    return Task(
        id=f"package:{context.name}:{action}", domain="package", action=action,
        inputs=[context.description.path], outputs=outputs, deps=deps, workdir=workdir,
        env={"MACHINE": context.paths.machine}, cache_policy="never",
        log_path=context.paths.logs_dir / f"package-{context.name}-{action}.log",
        placeholder=True,
    )
