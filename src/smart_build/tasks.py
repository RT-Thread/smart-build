"""Compatibility facade; product planning lives outside the execution engine."""

from .engine.tasks import ArtifactRef, Task, TaskExecution, TaskGraph
from .planner import SDCARD_IMAGE_TASK_ID, create_default_plan, register_target, tasks_for_target, validate_target


def __getattr__(name):
    from . import planner

    return getattr(planner, name)
