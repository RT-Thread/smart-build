"""Explicit in-tree integration points; no filesystem or entry-point discovery."""

import importlib

from .errors import SmartBuildError


PACKAGE_BACKEND_MODULES = ()
TARGET_PROVIDER_MODULES = ()


def load_registrations(module_names):
    for name in module_names:
        if not isinstance(name, str) or not name.startswith("smart_build.domains."):
            raise SmartBuildError("CONFIG", f"registration must reference an in-tree domain module: {name}")
        importlib.import_module(name)
