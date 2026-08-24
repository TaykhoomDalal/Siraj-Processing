#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from siraj_processing import (
    DATA_ROOT,
    process_variant_pairs,
    validate_runtime_lock,
    validate_sources,
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    validate_runtime_lock()
    before = validate_sources()
    result = process_variant_pairs(ROOT, DATA_ROOT, full=args.full)
    if before != validate_sources():
        raise RuntimeError("source changed during variant-pair processing")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
