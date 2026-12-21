"""Attempt snapshots and validated publication under the caller's project lock."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

from resource_manager import STRUCTURED, checked_path, normalize, records


def _paths(root, work, writes, reads):
    root = root.absolute()
    relative = work.relative_to(root).as_posix()
    if not relative.startswith(".dv-agent/work/"):
        raise ValueError(f"expected a fresh directory under .dv-agent/work: {work}")
    checked_path(root, relative, directory=True)
    writes = normalize(root, writes)
    inputs = [name for name in normalize(root, reads, read_only=True) if name not in writes]
    normalize(root, writes + inputs, read_only=True)
    return writes, inputs


def _digest(path):
    if not path.exists():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def prepare(root: Path, work: Path, writes: list[str], reads: list[str] | None = None) -> dict:
    """Create a private baseline, input snapshot and editable copies for this attempt."""
    writes, inputs = _paths(root, work, writes, [] if reads is None else reads)
    if work.exists():
        raise ValueError(f"attempt already exists: {work}")
    for name in inputs:
        if not (root / name).exists():
            raise ValueError(f"missing input: {name}")
    work.mkdir(parents=True)
    dirs = {f"{part}_dir": str(work / part) for part in ("build", "sim", "stage", "input")}
    for path in dirs.values():
        Path(path).mkdir()
    baseline = {}
    for name in writes + inputs:
        source = root / name
        snapshot = work / ("base" if name in writes else "input") / name
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        if source.exists():
            shutil.copyfile(source, snapshot)
        baseline[name] = _digest(snapshot)
        if name in writes:
            target = work / "stage" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if snapshot.exists():
                shutil.copyfile(snapshot, target)
    manifest = {"baseline": baseline, "writes": writes, "inputs": inputs}
    (work / "snapshot.json").write_text(json.dumps(manifest), encoding="utf-8")
    return dict(dirs, work_dir=str(work),
                staged={name: str(work / "stage" / name) for name in writes},
                inputs={name: str(work / "input" / name) for name in inputs})


def _equal(left, right):
    # Python's equality treats True and 1 as identical JSON values.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def _merge(name, base, current, staged):
    if base is None or current is None or staged is None:
        raise ValueError(f"file conflict, retry serially: {name}")
    result = current.copy()
    for key in dict.fromkeys([*base, *staged]):
        original, live, new = base.get(key), current.get(key), staged.get(key)
        if _equal(original, new) or _equal(live, new):
            continue
        if not _equal(original, live):
            raise ValueError(f"merge conflict in {name}, id={key!r}")
        if new is None:
            result.pop(key)
        else:
            result[key] = new
    if name.lower().endswith(".jsonl"):
        return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in result.values())
    return json.dumps(list(result.values()), ensure_ascii=False, indent=2) + "\n"


def publish(root: Path, work: Path, writes: list[str], reads: list[str] | None = None) -> dict:
    """Validate the entire write set before replacing any file. Retain stage for retries."""
    writes, inputs = _paths(root, work, writes, [] if reads is None else reads)
    manifest = json.loads(checked_path(work, "snapshot.json").read_text(encoding="utf-8"))
    if manifest["writes"] != writes or manifest["inputs"] != inputs:
        raise ValueError("attempt file set changed")
    hashes = manifest["baseline"]
    for name in inputs:
        if (_digest(root / name) != hashes[name] or
                _digest(checked_path(work, "input/" + name)) != hashes[name]):
            raise ValueError(f"input changed: {name}")
    pending = {}
    merged = []
    for name in writes:
        base = checked_path(work, "base/" + name)
        staged = checked_path(work, "stage/" + name)
        current = root / name
        if _digest(base) != hashes[name]:
            raise ValueError(f"baseline changed: {name}")
        if not staged.exists():
            raise ValueError(f"missing staged output: {name}")
        structured = staged.suffix.lower() in STRUCTURED
        proposed = records(staged) if structured else None
        if structured and proposed is None and base.exists() and records(base) is not None:
            raise ValueError(f"expected a list of records with unique ids: {name}")
        new_hash = _digest(staged)
        live_hash = _digest(current)
        if new_hash in (hashes[name], live_hash):
            continue
        content = None
        if live_hash != hashes[name]:
            if not structured or live_hash is None:
                raise ValueError(f"file conflict, retry serially: {name}")
            content = _merge(name, records(base) if base.exists() else {},
                             records(current), proposed).encode("utf-8")
            if hashlib.sha256(content).hexdigest() == live_hash:
                continue
            merged.append(name)
        pending[name] = (staged, content, live_hash)

    # Temporary files share their destination filesystem. A replay after an
    # interrupted batch skips identical files and rechecks every remaining one.
    replacements = {}
    try:
        for name, (staged, content, _) in pending.items():
            target = checked_path(root, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
                replacements[name] = Path(tmp.name)
                if content is None:
                    with staged.open("rb") as stream:
                        shutil.copyfileobj(stream, tmp)
                else:
                    tmp.write(content)
            if target.exists():
                shutil.copymode(target, tmp.name)
        for name, (_, _, expected) in pending.items():
            if _digest(checked_path(root, name)) != expected:
                raise ValueError(f"file changed during publication: {name}")
        for name, tmp_path in replacements.items():
            os.replace(tmp_path, root / name)
    finally:
        for tmp_path in replacements.values():
            tmp_path.unlink(missing_ok=True)
    return {"published": list(pending), "merged": merged}
