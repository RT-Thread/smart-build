from copy import deepcopy

from .cache import path_record


SECTION_RULES = {
    "app": ("apps", "append"),
    "package": ("packages", "append"),
    "rootfs": ("rootfs", "replace"),
    "images": ("images", "replace"),
    "busybox": ("busybox", "merge"),
    "busybox_rootfs": ("busybox_rootfs", "merge"),
    "busybox_images": ("busybox_images", "merge"),
    "qemu": ("qemu", "merge"),
    "sdcard_image": ("sdcard_image", "merge"),
    "devicetree": ("devicetree", "replace"),
}


def task_manifest_sections(tasks, results=()):
    sections = {}
    by_id = {result.task_id: result for result in results}
    for task in tasks:
        result = by_id.get(task.id)
        fields = task.manifest_fields if result is None else result.metadata
        for key, raw in fields.items():
            value = deepcopy(raw)
            if key not in SECTION_RULES:
                sections.setdefault("extensions", {}).setdefault(key, {})[task.id] = value
                continue
            section, strategy = SECTION_RULES[key]
            if key in {"app", "package"} and task.outputs:
                value["artifact"] = path_record(task.outputs[0])
                value["content_sha256"] = value["artifact"].get("content_sha256")
                if key == "package":
                    value["checksum"] = value["artifact"].get("sha256")
            if strategy == "append":
                sections.setdefault(section, []).append(value)
            elif strategy == "merge":
                sections.setdefault(section, {}).update(value)
            else:
                sections[section] = value
    return sections
