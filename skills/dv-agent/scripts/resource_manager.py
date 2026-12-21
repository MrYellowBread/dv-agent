"""工作区文件预留。调用方持有项目锁并在同一事务内登记运行中的写集。"""
from __future__ import annotations

import json
import re
import stat
from pathlib import Path


OUTPUTS = {"plan", "knowledge", "regression", "issues", "evidence", "reports", "schedule", "status"}
STRUCTURED = {".json", ".jsonl"}
_DEVICE = re.compile(r"^(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$) *(?:\.|$)", re.I)


def checked_path(root: Path, name: str, directory=False) -> Path:
    """Check every component, including dangling links and Windows junctions."""
    path = root
    parts = name.split("/")
    for index, part in enumerate(parts):
        if (not part or part.endswith((" ", ".")) or _DEVICE.match(part)
                or re.search(r'[\x00-\x1f<>:"\\|?*]', part)):
            raise ValueError(f"unsafe path: {name}")
        path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(info.st_mode) or
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError(f"linked path: {path}")
        if directory or index < len(parts) - 1:
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError(f"expected directory: {path}")
        elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f"expected unlinked regular file: {path}")
    return path


def _overlap(left, right):
    a, b = left.casefold() + "/", right.casefold() + "/"
    return a.startswith(b) or b.startswith(a)


def normalize(root: Path, writes: list[str], *, read_only=False) -> list[str]:
    """Return portable project-relative paths for individual workspace files."""
    if not isinstance(writes, list):
        raise ValueError("expected a list of file names")
    result = []
    for item in writes:
        if not isinstance(item, str):
            raise ValueError("expected a file name")
        name = item.replace("\\", "/")
        parts = name.split("/")
        workspace = len(parts) >= 3 and parts[0] == ".dv-agent" and parts[1] in OUTPUTS
        project_input = (read_only and not any(p.startswith(".") for p in parts)
                         and (Path(name).suffix.lower() in {
                             ".sv", ".svh", ".v", ".vh", ".vhd", ".vhdl", ".f", ".flist",
                             ".tcl", ".sva", ".md", ".rst", ".txt", ".csv", ".log", ".pdf"
                         } or parts[-1] == "Makefile"))
        if not (workspace or project_input):
            raise ValueError(f"outside workspace outputs: {name}")
        checked_path(root, name)
        if any(_overlap(name, other) for other in result):
            raise ValueError(f"duplicate or overlapping path: {name}")
        result.append(name)
    return result


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def records(path: Path) -> dict | None:
    """Return an ID index. Other valid JSON shapes require exclusive access."""
    text = path.read_text(encoding="utf-8-sig")
    try:
        if path.suffix.lower() == ".jsonl":
            data = [json.loads(line, object_pairs_hook=_object)
                    for line in text.split("\n") if line.strip()]
        else:
            data = json.loads(text, object_pairs_hook=_object)
        json.dumps(data, allow_nan=False)
    except ValueError as exc:
        raise ValueError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, list):
        return None
    if data and not any(isinstance(r, dict) and "id" in r for r in data):
        return None
    result = {}
    for row in data:
        key = row.get("id") if isinstance(row, dict) else None
        if type(key) not in (str, int) or not str(key).strip() or key in result:
            raise ValueError(f"missing, invalid or duplicate id in {path}: {key!r}")
        result[key] = row
    return result


def conflicts(writes: list[str], active: list[list[str]], root: Path | None = None,
              serial: bool = False) -> bool:
    """Compare normalized reservations. A new JSON(L) file may start as an ID list."""
    for name in writes:
        for group in active:
            for taken in group:
                if not _overlap(name, taken):
                    continue
                if serial or name != taken or Path(name).suffix.lower() not in STRUCTURED:
                    return True
                if root is not None:
                    path = checked_path(root, name)
                    if path.exists() and records(path) is None:
                        return True
    return False
