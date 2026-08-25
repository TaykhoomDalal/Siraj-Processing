from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def require_candidate_mode(
    candidate_manifest: Path | None,
    *,
    full: bool,
    curated_only: bool,
) -> None:
    require(
        candidate_manifest is None or full != curated_only,
        "--candidate-manifest requires exactly one of --full or "
        "--curated-only",
    )


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def arrow_table(frame) -> pa.Table:
    return pa.Table.from_pandas(
        frame, preserve_index=False
    ).replace_schema_metadata(None)


def write_parquet(frame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.unlink(missing_ok=True)
    pq.write_table(
        arrow_table(frame),
        temporary,
        compression="zstd",
        use_dictionary=True,
        write_statistics=True,
    )
    os.replace(temporary, path)


def schema_record(path: Path) -> list[dict[str, str]]:
    return [
        {"name": field.name, "type": str(field.type)}
        for field in pq.read_schema(path)
    ]
