#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import require, sha256
from siraj_processing import load_manifest


def verify(path: Path, record: dict) -> None:
    require(path.is_file(), f"missing file: {path}")
    require(path.stat().st_size == record["bytes"], f"size mismatch: {path}")
    observed = sha256(path)
    require(
        observed == record["sha256"],
        f"{path}: expected sha256 {record['sha256']}, got {observed}",
    )


def download(
    url: str,
    path: Path,
    record: dict,
    timeout_seconds: float,
    attempts: int,
) -> None:
    if path.is_file():
        verify(path, record)
        return
    require(not path.exists(), f"refusing to overwrite unexpected path: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    request = urllib.request.Request(
        url, headers={"User-Agent": "Siraj-Processing/1.0"}
    )
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        temporary.unlink(missing_ok=True)
        try:
            with urllib.request.urlopen(
                request,
                timeout=timeout_seconds,
            ) as source:
                with temporary.open("wb") as target:
                    shutil.copyfileobj(source, target)
            verify(temporary, record)
            os.replace(temporary, path)
            return
        except (
            OSError,
            RuntimeError,
            TimeoutError,
            urllib.error.URLError,
        ) as error:
            temporary.unlink(missing_ok=True)
            last_error = error
            if attempt < attempts:
                time.sleep(min(2 ** (attempt - 1), 8))
    raise RuntimeError(
        f"download failed after {attempts} attempts: {url}"
    ) from last_error


def reuse(source: Path, target: Path, record: dict) -> None:
    source = source.resolve()
    verify(source, record)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() and target.resolve() == source:
        return
    require(
        not target.exists() and not target.is_symlink(),
        f"refusing to overwrite unexpected path: {target}",
    )
    target.symlink_to(source)


def extract(archive: Path, target: Path, record: dict) -> None:
    if target.is_file():
        verify(target, record)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.unlink(missing_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        member = record["member"]
        require(member in bundle.namelist(), f"archive member missing: {member}")
        with bundle.open(member) as source, temporary.open("wb") as output:
            shutil.copyfileobj(source, output)
    verify(temporary, record)
    os.replace(temporary, target)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser()
    parser.add_argument("--reuse-preprocess", type=Path)
    parser.add_argument("--reuse-satmut", type=Path)
    parser.add_argument("--reuse-mpra-supplement", type=Path)
    parser.add_argument("--reuse-methods-supplement", type=Path)
    parser.add_argument("--reuse-supplement", type=Path)
    parser.add_argument(
        "--candidate-manifest",
        type=Path,
        help=(
            "reviewed-refresh mode only: prepare sources declared by this "
            "explicit candidate manifest"
        ),
    )
    parser.add_argument("--candidate-manifest-sha256")
    parser.add_argument("--timeout-seconds", type=float, default=300.0)
    parser.add_argument("--download-attempts", type=int, default=3)
    args = parser.parse_args()
    require(args.timeout_seconds > 0, "--timeout-seconds must be positive")
    require(args.download_attempts >= 1, "--download-attempts must be >= 1")
    data_root = root / "data"
    sources = load_manifest(
        args.candidate_manifest,
        args.candidate_manifest_sha256,
    )["sources"]
    assets = sources["assets"]

    reuse_paths = {
        "data_preprocess.zip": args.reuse_preprocess,
        "data_satmut.zip": args.reuse_satmut,
        "41586_2026_10121_MOESM4_ESM.xlsx": args.reuse_mpra_supplement,
        "41586_2026_10121_MOESM5_ESM.xlsx": args.reuse_methods_supplement,
        "41586_2026_10121_MOESM9_ESM.xlsx": args.reuse_supplement,
    }
    require(
        set(reuse_paths) == set(assets),
        "source manifest asset set changed",
    )
    for name, record in assets.items():
        target = data_root / record["download_path"]
        if reuse_paths[name] is not None:
            reuse(reuse_paths[name], target, record)
        else:
            download(
                record["url"],
                target,
                record,
                timeout_seconds=args.timeout_seconds,
                attempts=args.download_attempts,
            )

    for record in sources["extracted_members"].values():
        archive = data_root / assets[record["archive"]]["download_path"]
        extract(archive, data_root / record["source_path"], record)

    for record in assets.values():
        if "source_path" not in record:
            continue
        supplement = data_root / record["download_path"]
        supplement_target = data_root / record["source_path"]
        if not supplement_target.exists():
            require(
                not supplement_target.is_symlink(),
                f"refusing to replace broken link: {supplement_target}",
            )
            supplement_target.parent.mkdir(parents=True, exist_ok=True)
            supplement_target.symlink_to(
                os.path.relpath(
                    supplement,
                    start=supplement_target.parent,
                )
            )
        verify(supplement_target, record)
    print(
        f"prepared pinned Siraj inputs from manifest.json under "
        f"{data_root}"
    )


if __name__ == "__main__":
    main()
