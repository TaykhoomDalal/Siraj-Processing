#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import require
from release import safe_relative_path
from siraj_processing import ROOT, load_manifest


def main() -> None:
    manifest = load_manifest()
    paths = []
    for dataset in manifest["outputs"]["datasets"].values():
        for record in dataset.get("full_partitions", {}).values():
            relative = safe_relative_path(record["path"])
            require(
                relative.name.endswith("-full.parquet"),
                f"unexpected full-output filename: {relative}",
            )
            paths.append(ROOT / relative)
    require(paths, "manifest declares no full outputs")
    for path in paths:
        require(not path.is_symlink(), f"refusing to remove symlink: {path}")
        path.unlink(missing_ok=True)
    print(f"removed {len(paths)} manifest-declared full output files")


if __name__ == "__main__":
    main()
