"""Identify an independently launchable copy of a missing registered program."""
from collections import defaultdict
from contextlib import closing
import os
from pathlib import Path
import struct
from subprocess import TimeoutExpired
from stat import FILE_ATTRIBUTE_REPARSE_POINT


def shortcut_target_stamp(shortcut):
    try:
        with open(shortcut, "rb") as stream:
            header = stream.read(76)
    except OSError:
        return None
    if len(header) != 76 or header[:20] != bytes.fromhex("4c0000000114020000000000c000000000000046"):
        return None
    modified, size = struct.unpack_from("<QI", header, 44)
    return (size, modified) if size and modified else None


def find_moved_programs(catalog, missing, verify, eligible):
    expected = defaultdict(list)
    for shortcut, name, target in missing:
        stamp = shortcut_target_stamp(shortcut)
        if stamp and not os.path.exists(target):
            old = Path(target)
            expected[(old.name.casefold(), old.parent.name.casefold(), *stamp)].append((name, target))
    if not expected:
        return []
    sizes = sorted({key[2] for key in expected})
    matches = defaultdict(set)
    with closing(catalog.connect()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='files'").fetchone():
            return []
        for start in range(0, len(sizes), 400):
            batch = sizes[start:start+400]
            marks = ",".join("?" for _ in batch)
            for path, in db.execute(f"SELECT path FROM files WHERE extension='exe' AND size IN ({marks})", batch):
                candidate = Path(path)
                try:
                    stat = candidate.stat()
                    stamp = stat.st_mtime_ns // 100 + 116444736000000000
                    key = candidate.name.casefold(), candidate.parent.name.casefold(), stat.st_size, stamp
                    if (key in expected and eligible(path) and
                            not any(p.lstat().st_file_attributes & FILE_ATTRIBUTE_REPARSE_POINT
                                    for p in (candidate, *candidate.parents))):
                        matches[key].add(path)
                except (OSError, RuntimeError):
                    continue
    candidates = []
    for key, paths in matches.items():
        entries = set(expected[key])
        if len(paths) == 1 and len(entries) == 1:
            name, old = entries.pop()
            candidates.append({"path":next(iter(paths)), "name":name, "oldTarget":old})
    if not candidates:
        return []
    try:
        trusted = set(verify(candidates))
    except (OSError, RuntimeError, TimeoutExpired):
        # An unavailable signature provider cannot establish a new program's identity.
        return []
    return [(c["path"], c["name"]) for c in candidates if c["path"] in trusted]
