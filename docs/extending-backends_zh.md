[English](extending-backends.md) | **中文**

# 后端与 target 扩展契约

已有家族的板卡通过 `boards/<machine>/board.yaml` 及配置文件扩展，已有软件包
后端通过 `package.yaml` 选择，两者都不需要修改执行引擎。数据契约见
[板卡指南](boards/creating-board_zh.md)和[软件包参考](packages/package-yaml_zh.md)。

## 软件包后端

仓库内后端通过
`smart_build.package_backends.register_package_backend(name, create_tasks, describe_tasks)`
显式注册。内置注册入口位于 `domains/package.py`，新增领域模块登记在
`registrations.PACKAGE_BACKEND_MODULES` 中，由该模块导入时调用注册函数。
不需要编辑已有 executor 模块，也不提供第三方模块自动发现。
模块导入时只应注册 provider，宿主机检查应延迟到构建回调中。

两个 provider 都接收 `PackageBuildContext`，返回 `Task` 或 `list[Task]`。
上下文包含路径、包名称与描述、已解析的包选择、工具链、可选命令 runner 与 Env
软件包环境，以及具体的依赖 prefix 名称。`describe_tasks` 不要求编译器已安装，
也不能执行命令；它描述与真实执行相同的任务 ID、依赖和声明输出。
注册名对应软件包元数据 `build` 下的键。重复注册和同时选择多个后端都会报错。
`native` 是兼容旧 C/host-tool 构建的默认后端，不是新增的 YAML 后端键。

软件包规划器会添加解析后的软件包依赖并组装目标 IPKG 任务；host-only 包不进入
IPKG。构建任务通过 `library` 或 `executable` manifest 字段提供已有的安装文件
契约。新后端必须实现此契约，才能参与 rootfs 组装。

## 构建目标

仓库内目标通过 `smart_build.planner.register_target(name, provider)` 注册。
其领域模块登记在 `registrations.TARGET_PROVIDER_MODULES` 中，由 CLI/规划器加载。
Provider 接收 `BuildContext`，其中包含机器元数据、路径、配置快照、工具链、
预览或执行模式、jobs 及 verbose 设置；它返回包含所有依赖的完整任务图。
重复名称和内置 target 名称不能注册。任务图会校验依赖环、缺失任务、重复 ID、
输出归属，以及输出和日志是否位于机器构建目录内。

## 任务执行

从 `smart_build.engine.tasks` 导入 `Task` 和 `TaskGraph`。Executor 接收可访问
任务属性的执行数据对象，通过 `task.manifest_fields` 发布运行时元数据，通过
`task.dependency_metadata(task_id)` 获取已声明依赖的完成结果。调度执行不修改
原任务声明，缓存命中时会恢复完成结果的元数据。
发布的结果元数据必须能够序列化为 JSON。

消费的源码、配置、工具身份和环境值必须声明在 inputs 或 `cache_extra` 中。
导入的实现辅助文件使用 `implementation_inputs`，显式的 recipe 版本变化使用
`recipe_version`。executor 调用的默认参数计入 recipe 指纹：参数化的值应通过
默认参数传入（`def executor(task, log, payload=value)`），这样改值会使其失效；
仅存在于可变闭包状态中的值不参与指纹。输入符号链接会纳入被引用
内容，目录类产物还会记录其内部符号链接指向的内容。`reused` 这类只描述本次
运行、不决定产物字节的字段应通过 `provenance_fields`（`manifest_fields` 的
点号路径）声明：它们保留在 manifest 中，但不进入缓存签名，未变化的二次构建
仍可命中缓存。输出默认校验内容指纹，`exists` 策略只用于允许后续修改的准备
目录。受信任的 executor 不受 sandbox 约束，共享下载和 RT-Thread 源码操作仍
由领域代码管理并自行校验。

适用时保留已有领域 manifest section，其他元数据汇总至
`extensions[section][task_id]`。通用 writer 拒绝覆盖保留的外层字段。
