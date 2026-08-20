#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import require, sha256, write_json


ZENODO = "https://zenodo.org/api/records/15297965/files"
ASSETS = {
    "data_preprocess.zip": {
        "url": f"{ZENODO}/data_preprocess.zip/content",
        "size": 970_231_136,
        "sha256": (
            "805b2459f3eea2f92c4d743724d05d87c290ae99f53aaf9b786e5393a8b0f303"
        ),
    },
    "data_satmut.zip": {
        "url": f"{ZENODO}/data_satmut.zip/content",
        "size": 93_320_206,
        "sha256": (
            "57f1eca135327200fb5a354d280b880265f9c5156085f8ddcc8384dee74f2a76"
        ),
    },
    "41586_2026_10121_MOESM9_ESM.xlsx": {
        "url": (
            "https://static-content.springer.com/esm/"
            "art%3A10.1038%2Fs41586-026-10121-6/MediaObjects/"
            "41586_2026_10121_MOESM9_ESM.xlsx"
        ),
        "size": 1_617_092,
        "sha256": (
            "92929b4cef82797237c4c2be770feb744daa97255ac6dbfe3d53d5a34c996fbb"
        ),
    },
    "41586_2026_10121_MOESM4_ESM.xlsx": {
        "url": (
            "https://static-content.springer.com/esm/"
            "art%3A10.1038%2Fs41586-026-10121-6/MediaObjects/"
            "41586_2026_10121_MOESM4_ESM.xlsx"
        ),
        "size": 40_795_798,
        "sha256": (
            "4b6e20d1789021ee8f11f57af366a65680d25496de9351a9e781e9424716d824"
        ),
    },
    "41586_2026_10121_MOESM5_ESM.xlsx": {
        "url": (
            "https://static-content.springer.com/esm/"
            "art%3A10.1038%2Fs41586-026-10121-6/MediaObjects/"
            "41586_2026_10121_MOESM5_ESM.xlsx"
        ),
        "size": 19_928_224,
        "sha256": (
            "3e62a3876b70e9c75951df26ed09ba552c3ba6f9f3b318934c1b01a5a42403b1"
        ),
    },
}
MEMBERS = {
    "data_preprocess.zip": {
        "data/preprocess/core_mpra.txt.gz": (
            "core_mpra.txt.gz",
            "87f842579dc82ce9cabb3f0cc92cf18e595b7238aed93585fd1f78f81e49be4e",
        ),
        "data/preprocess/haplos/haplos_master_table.txt.gz": (
            "haplos_master_table.txt.gz",
            "b6153ea0cf2dbefd18617ce2b29b85f924818af533de665e5f12ce781d69fee4",
        ),
    },
    "data_satmut.zip": {
        "data/satmut/satmut.txt.gz": (
            "satmut.txt.gz",
            "1e730c72325670856fdee67671e89ebc87874918299cb14dcb98407722ac3fd1",
        ),
        "data/satmut/satmut_sequences.txt.gz": (
            "satmut_sequences.txt.gz",
            "dd0080c8d451710e766e6b2dadb35e952da680183d47eb5775adc7fbaf91dea0",
        ),
    },
}


def verify(path: Path, record: dict) -> None:
    require(path.is_file(), f"missing file: {path}")
    require(path.stat().st_size == record["size"], f"size mismatch: {path}")
    observed = sha256(path)
    require(
        observed == record["sha256"],
        f"{path}: expected sha256 {record['sha256']}, got {observed}",
    )


def download(url: str, path: Path, record: dict) -> None:
    if path.is_file():
        verify(path, record)
        return
    require(not path.exists(), f"refusing to overwrite unexpected path: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    request = urllib.request.Request(
        url, headers={"User-Agent": "Siraj-Processing/1.0"}
    )
    with urllib.request.urlopen(request, timeout=300) as source:
        with temporary.open("wb") as target:
            shutil.copyfileobj(source, target)
    verify(temporary, record)
    os.replace(temporary, path)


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


def extract(archive: Path, member: str, target: Path, expected: str) -> None:
    if target.is_file():
        require(sha256(target) == expected, f"hash mismatch: {target}")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    with zipfile.ZipFile(archive) as bundle:
        require(member in bundle.namelist(), f"archive member missing: {member}")
        with bundle.open(member) as source, temporary.open("wb") as output:
            shutil.copyfileobj(source, output)
    require(sha256(temporary) == expected, f"member hash mismatch: {member}")
    os.replace(temporary, target)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser()
    parser.add_argument("--reuse-preprocess", type=Path)
    parser.add_argument("--reuse-satmut", type=Path)
    parser.add_argument("--reuse-mpra-supplement", type=Path)
    parser.add_argument("--reuse-methods-supplement", type=Path)
    parser.add_argument("--reuse-supplement", type=Path)
    args = parser.parse_args()
    data_root = root / "data"

    reuse_paths = {
        "data_preprocess.zip": args.reuse_preprocess,
        "data_satmut.zip": args.reuse_satmut,
        "41586_2026_10121_MOESM4_ESM.xlsx": args.reuse_mpra_supplement,
        "41586_2026_10121_MOESM5_ESM.xlsx": args.reuse_methods_supplement,
        "41586_2026_10121_MOESM9_ESM.xlsx": args.reuse_supplement,
    }
    downloads = data_root / "downloads"
    source_root = data_root / "source"
    records = {}
    for name, record in ASSETS.items():
        target = downloads / name
        if reuse_paths[name] is not None:
            reuse(reuse_paths[name], target, record)
        else:
            download(record["url"], target, record)
        records[name] = {
            **record,
            "local_path": str(target.relative_to(data_root)),
        }

    for archive_name, members in MEMBERS.items():
        archive = downloads / archive_name
        for member, (target_name, expected) in members.items():
            extract(archive, member, source_root / target_name, expected)

    for name in (
        "41586_2026_10121_MOESM4_ESM.xlsx",
        "41586_2026_10121_MOESM5_ESM.xlsx",
        "41586_2026_10121_MOESM9_ESM.xlsx",
    ):
        supplement = downloads / name
        supplement_target = source_root / name
        if not supplement_target.exists():
            supplement_target.symlink_to(Path("../downloads") / name)
        require(
            sha256(supplement_target) == ASSETS[name]["sha256"],
            f"supplement source link changed: {name}",
        )
    write_json(
        data_root / "input_manifest.json",
        {
            "zenodo_record": "15297965",
            "nature_doi": "10.1038/s41586-026-10121-6",
            "assets": records,
            "extracted_members": {
                target_name: {
                    "archive": archive_name,
                    "member": member,
                    "sha256": expected,
                }
                for archive_name, members in MEMBERS.items()
                for member, (target_name, expected) in members.items()
            },
        },
    )
    print(f"prepared pinned Siraj inputs under {data_root}")


if __name__ == "__main__":
    main()
