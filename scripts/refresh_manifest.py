#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from process import summarize
from release import build_release


def main() -> None:
    manifest = build_release(full=True, refresh_manifest=True)
    print(
        json.dumps(
            summarize(manifest),
            indent=2,
            sort_keys=True,
        )
    )
    print("refreshed manifest.json from a staged full release")


if __name__ == "__main__":
    main()
