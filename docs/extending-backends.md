**English** | [中文](extending-backends_zh.md)

# Backend and target extension contracts

Existing board families are extended through `boards/<machine>/board.yaml` and
its configuration files. Existing package backends are selected by `package.yaml`.
Neither requires changes to the execution engine. See the [board guide](boards/creating-board.md)
and [package reference](packages/package-yaml.md) for those data contracts.

## Package backends

In-tree implementations register through
`smart_build.package_backends.register_package_backend(name, create_tasks, describe_tasks)`.
Built-in registrations are in `domains/package.py`. Add new domain modules to
`registrations.PACKAGE_BACKEND_MODULES`; those modules explicitly call the
registration function when imported. Existing executor modules do not need
editing. There is no automatic third-party module discovery.
Module imports should only register providers; defer host probes to build callbacks.

Both providers receive `PackageBuildContext` and return `Task` or `list[Task]`.
The context contains paths, package name and description, the resolved package
selection, toolchain, optional command runner and Env packages, and concrete
dependency-prefix names. `describe_tasks` must not require an installed compiler
or execute commands; it describes the same IDs, dependencies, and declared outputs.
The registered name selects the matching key under `build` in package metadata.
Duplicate registrations and multiple backend keys are errors. `native` is the
legacy C/host-tool backend fallback, not a new YAML backend key.

The package planner attaches resolved package dependencies and assembles target
IPKG tasks. Host-only packages do not enter IPKG assembly. Build tasks expose
`library` or `executable` manifest fields with the existing install-file contract.
New backends must implement this contract to participate in rootfs assembly.

## Targets

In-tree targets register through `smart_build.planner.register_target(name, provider)`.
List their domain modules in `registrations.TARGET_PROVIDER_MODULES` for loading
by the CLI/planner.
The provider receives `BuildContext` with machine metadata, paths, the configuration
snapshot, toolchain, preview/execution mode, jobs, and verbose settings. It returns
a complete task graph, including its dependencies. Duplicate or built-in target
names cannot be registered. The graph is validated for dependency cycles, missing
tasks, duplicate IDs, output ownership, and machine-directory output/log bounds.

## Task execution

Import `Task` and `TaskGraph` from `smart_build.engine.tasks`. Executors receive
an execution payload that exposes task properties. Publish runtime metadata through
`task.manifest_fields`; consume a declared dependency's completed metadata through
`task.dependency_metadata(task_id)`. Scheduled execution leaves the original task
declaration unchanged, and cache hits restore the completed result metadata.
Published result metadata must be JSON-serializable.

Declare every consumed source, configuration, tool identity, and environment value
in task inputs or `cache_extra`. Use `implementation_inputs` for imported recipe
helpers and `recipe_version` for explicit recipe changes. Executor call defaults
are part of the recipe fingerprint: pass a parameterised value as a default
argument (`def executor(task, log, payload=value)`) so changing it invalidates the
cache. Values reachable only through mutable closure state are not fingerprinted.
Input links include
their referenced content, and directory outputs record nested symlink referents.
Report run-only facts such as reuse flags through `provenance_fields` (dotted
`manifest_fields` paths); those fields stay in the manifest but are dropped from
cache signatures so an unchanged rebuild still hits. Output validation defaults
to content fingerprints; the `exists` policy is limited to intentionally mutable
preparation trees. Trusted executors are not sandboxed: shared downloads and
RT-Thread source operations remain domain-managed resources and require their
own validation.

Keep legacy domain manifest sections where applicable. Additional metadata is
aggregated under `extensions[section][task_id]`. The generic writer rejects
attempts to overwrite its reserved envelope fields.
