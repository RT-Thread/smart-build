import hashlib
import json
from pathlib import Path

from ..errors import SmartBuildError


def path_record(path):
    candidate = Path(path)
    if not candidate.exists() and not candidate.is_symlink():
        return {"path": str(candidate), "exists": False}
    if candidate.is_symlink():
        fingerprint = sha256_path(candidate)
        return {
            "path": str(candidate),
            "exists": True,
            "type": "symlink",
            "mode": _mode(candidate, follow_symlinks=False),
            "target": str(candidate.readlink()),
            "sha256": fingerprint,
            "fingerprint": fingerprint,
        }
    if candidate.is_file():
        content = content_sha256(candidate)
        fingerprint = _sha256_json({
            "type": "file", "mode": _mode(candidate), "content_sha256": content,
        })
        return {
            "path": str(candidate),
            "exists": True,
            "type": "file",
            "mode": _mode(candidate),
            "sha256": fingerprint,
            "fingerprint": fingerprint,
            "content_sha256": content,
        }
    if candidate.is_dir():
        entries = _directory_entries(candidate)
        fingerprint = _sha256_json(entries)
        return {
            "path": str(candidate),
            "exists": True,
            "type": "directory",
            "mode": _mode(candidate),
            "entries": entries,
            "sha256": fingerprint,
            "fingerprint": fingerprint,
        }
    return {
        "path": str(candidate),
        "exists": True,
        "type": "other",
        "sha256": None,
    }


def sha256_path(path):
    candidate = Path(path)
    if candidate.is_symlink():
        payload = {
            "type": "symlink",
            "mode": _mode(candidate, follow_symlinks=False),
            "target": str(candidate.readlink()),
        }
        return _sha256_json(payload)
    if candidate.is_dir():
        return _sha256_json(_directory_entries(candidate))
    if candidate.is_file():
        payload = {
            "type": "file",
            "mode": _mode(candidate),
            "content_sha256": content_sha256(candidate),
        }
        return _sha256_json(payload)
    raise SmartBuildError("INTERNAL", f"cannot checksum missing path {candidate}")


def content_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def input_record(path, ancestors=frozenset()):
    """Record link identity and the content actually read through input links."""
    candidate = Path(path)
    record = path_record(candidate)
    if not record.get("exists"):
        return record
    try:
        resolved = resolve_path(candidate)
    except (OSError, RuntimeError) as exc:
        raise SmartBuildError("BUILD", f"cannot resolve input {candidate}: {exc}") from exc
    if resolved in ancestors:
        raise SmartBuildError("BUILD", f"cyclic input link: {candidate}")
    ancestors = ancestors | {resolved}
    if candidate.is_symlink():
        record["referent"] = input_record(resolved, ancestors - {resolved})
    elif candidate.is_dir():
        links = {}
        for child in sorted(candidate.rglob("*")):
            if child.is_symlink():
                links[child.relative_to(candidate).as_posix()] = input_record(child, ancestors)
        if links:
            record["link_inputs"] = links
    return record


def resolve_path(path):
    try:
        return Path(path).resolve(strict=True)
    except FileNotFoundError:
        return Path(path).resolve(strict=False)


def _directory_entries(directory):
    entries = []
    for child in sorted(directory.rglob("*"), key=lambda item: item.relative_to(directory).as_posix()):
        relative = child.relative_to(directory).as_posix()
        if child.is_symlink():
            entries.append(
                {
                    "path": relative,
                    "type": "symlink",
                    "mode": _mode(child, follow_symlinks=False),
                    "target": str(child.readlink()),
                }
            )
        elif child.is_file():
            entries.append(
                {
                    "path": relative,
                    "type": "file",
                    "mode": _mode(child),
                    "content_sha256": content_sha256(child),
                }
            )
        elif child.is_dir():
            entry_type = "empty-directory" if not any(child.iterdir()) else "directory"
            entries.append(
                {
                    "path": relative,
                    "type": entry_type,
                    "mode": _mode(child),
                }
            )
    return entries


def _mode(path, follow_symlinks=True):
    return oct(Path(path).stat(follow_symlinks=follow_symlinks).st_mode & 0o7777)


def _sha256_json(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
