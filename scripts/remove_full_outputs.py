#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from release import remove_full_outputs
from siraj_processing import load_manifest


def main() -> None:
    manifest = load_manifest()
    count = remove_full_outputs(manifest)
    print(f"atomically removed {count} manifest-declared full output files")


if __name__ == "__main__":
    main()
