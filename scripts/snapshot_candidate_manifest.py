#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import os
import stat
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "manifest.json"


def sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def source_identity(metadata: os.stat_result) -> tuple[int, ...]:
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mode,
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
    )


def snapshot(source: Path, output: Path) -> str:
    source = source.expanduser().absolute()
    output = output.expanduser().absolute()
    if source.resolve(strict=False) == MANIFEST.resolve():
        raise RuntimeError(
            "candidate manifest must not be the working-tree manifest.json"
        )
    if source.is_symlink():
        raise RuntimeError(f"candidate manifest must not be a symlink: {source}")
    output.parent.mkdir(parents=True, exist_ok=True)
    source_flags = (
        os.O_RDONLY
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    output_flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    source_descriptor = os.open(source, source_flags)
    output_descriptor = -1
    try:
        before = os.fstat(source_descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise RuntimeError(
                f"candidate manifest is not a regular file: {source}"
            )
        output_descriptor = os.open(output, output_flags, 0o400)
        digest = hashlib.sha256()
        copied = 0
        while True:
            block = os.read(source_descriptor, 1 << 20)
            if not block:
                break
            digest.update(block)
            copied += len(block)
            written = 0
            while written < len(block):
                count = os.write(output_descriptor, block[written:])
                if count <= 0:
                    raise RuntimeError(
                        f"failed to write candidate snapshot: {output}"
                    )
                written += count
        os.fsync(output_descriptor)
        after = os.fstat(source_descriptor)
        path_after = os.stat(source, follow_symlinks=False)
        if (
            copied == 0
            or source_identity(before) != source_identity(after)
            or (path_after.st_dev, path_after.st_ino)
            != (before.st_dev, before.st_ino)
        ):
            raise RuntimeError(
                "candidate manifest changed or was replaced while snapshotting"
            )
    except BaseException:
        if output_descriptor >= 0:
            os.close(output_descriptor)
            output_descriptor = -1
        output.unlink(missing_ok=True)
        sync_directory(output.parent)
        raise
    finally:
        if output_descriptor >= 0:
            os.close(output_descriptor)
        os.close(source_descriptor)
    sync_directory(output.parent)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(snapshot(args.source, args.output))


if __name__ == "__main__":
    main()
