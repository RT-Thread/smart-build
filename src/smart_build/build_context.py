from dataclasses import dataclass


@dataclass(frozen=True)
class BuildContext:
    machine: object
    paths: object
    config: object
    toolchain: object = None
    resolve_real: bool = False
    jobs: int | None = None
    verbose: bool = False
