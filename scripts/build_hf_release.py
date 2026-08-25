#!/usr/bin/env python3
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import require
from release import safe_relative_path, sync_directory, verify_parquet
from siraj_processing import load_manifest


REPOSITORY_URL = "https://github.com/TaykhoomDalal/Siraj-Processing"
DOCUMENTATION_URL = f"{REPOSITORY_URL}/blob/main/README.md"
RELEASES = {
    "mpra": ("siraj-mpra", "MPRA/HF_DATASET_CARD.md"),
    "variant_pairs": (
        "siraj-variant-pairs",
        "Variant-Pairs/HF_DATASET_CARD.md",
    ),
    "saturation": (
        "siraj-saturation-mutagenesis",
        "Saturation-Mutagenesis/HF_DATASET_CARD.md",
    ),
}


def git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *arguments],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result.stdout.strip()


def git_blob_bytes(root: Path, revision: str, path: str) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(root), "show", f"{revision}:{path}"],
        check=True,
        capture_output=True,
        timeout=30,
    )
    return result.stdout


def require_clean_head(root: Path) -> str:
    require(
        Path(git(root, "rev-parse", "--show-toplevel")).resolve() == root,
        "processing repository root differs from the Git worktree root",
    )
    status = git(
        root,
        "status",
        "--porcelain=v1",
        "--untracked-files=all",
    )
    require(
        not status,
        "Hugging Face releases require a clean HEAD so the processing link "
        "identifies the exact released code",
    )
    commit = git(root, "rev-parse", "HEAD")
    require(
        len(commit) == 40
        and all(character in "0123456789abcdef" for character in commit),
        f"invalid processing commit: {commit}",
    )
    return commit


def arrow_schema_record(schema) -> list[dict[str, str]]:
    return [
        {"name": field.name, "type": str(field.type)}
        for field in schema
    ]


def copy_manifest_parquet(
    source: Path,
    target: Path,
    record: dict,
    schema: list[dict[str, str]],
) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.unlink(missing_ok=True)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(source, flags)
    try:
        source_stat = os.fstat(descriptor)
        require(
            stat.S_ISREG(source_stat.st_mode),
            f"release source is not a regular file: {source}",
        )
        require(
            source_stat.st_size == record["bytes"],
            f"release source byte size differs from manifest: {source}",
        )
        with os.fdopen(descriptor, "rb", closefd=False) as source_handle:
            parquet = pq.ParquetFile(source_handle)
            require(
                parquet.metadata.num_rows == record["rows"],
                f"release source row count differs from manifest: {source}",
            )
            require(
                arrow_schema_record(parquet.schema_arrow) == schema,
                f"release source schema differs from manifest: {source}",
            )
            source_handle.seek(0)
            digest = hashlib.sha256()
            copied = 0
            with temporary.open("wb") as target_handle:
                while True:
                    block = source_handle.read(1 << 20)
                    if not block:
                        break
                    target_handle.write(block)
                    digest.update(block)
                    copied += len(block)
                target_handle.flush()
                os.fsync(target_handle.fileno())
        require(
            copied == record["bytes"]
            and digest.hexdigest() == record["sha256"],
            f"release source bytes differ from manifest: {source}",
        )
    finally:
        os.close(descriptor)
    os.replace(temporary, target)
    sync_directory(target.parent)
    verify_parquet(target, record, schema, "staged Hugging Face file")


def render_card(
    source: bytes,
    target: Path,
    source_name: str,
    dataset_directory: str,
) -> bytes:
    processing_link = f"{REPOSITORY_URL}/tree/main/{dataset_directory}"
    text = source.decode("utf-8")
    require(
        text.count(processing_link) == 1
        and text.count(DOCUMENTATION_URL) == 1,
        f"dataset card must contain stable processing and documentation "
        f"links: {source_name}",
    )
    normalized = " ".join(text.split())
    require(
        "pretty_name:" in text
        and "tags:" in text
        and "  - genomics" in text
        and "no canonical machine-learning split" in normalized
        and "no official evaluation metric" in normalized,
        f"dataset card metadata or evaluation caveat is incomplete: "
        f"{source_name}",
    )
    require(
        not re.search(
            rf"{re.escape(REPOSITORY_URL)}/(?:tree|blob)/[0-9a-f]{{40}}/",
            text,
        ),
        f"dataset card contains a commit-specific GitHub URL: {source_name}",
    )
    payload = text.encode("utf-8")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.unlink(missing_ok=True)
    with temporary.open("wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, target)
    sync_directory(target.parent)
    return payload


def exact_flat_files(root: Path, expected: set[str]) -> None:
    require(root.is_dir(), f"missing release directory: {root}")
    observed = set()
    for child in root.iterdir():
        require(
            child.is_file() and not child.is_symlink(),
            f"unexpected staged release entry: {child}",
        )
        observed.add(child.name)
    require(
        observed == expected,
        f"release allowlist mismatch for {root}: "
        f"expected {sorted(expected)}, observed {sorted(observed)}",
    )


def verify_release_tree(
    release_root: Path,
    manifest: dict,
    rendered_cards: dict[str, bytes],
) -> None:
    expected_directories = {directory for directory, _ in RELEASES.values()}
    require(release_root.is_dir(), f"missing Hugging Face release: {release_root}")
    observed_directories = {child.name for child in release_root.iterdir()}
    require(
        observed_directories == expected_directories,
        "Hugging Face release directory allowlist differs",
    )
    for dataset_name, (directory, _) in RELEASES.items():
        target_root = release_root / directory
        dataset = manifest["outputs"]["datasets"][dataset_name]
        expected = {"README.md"}
        for record in dataset["partitions"].values():
            relative = safe_relative_path(record["path"])
            target = target_root / relative.name
            verify_parquet(
                target,
                record,
                dataset["arrow_schemas"]["curated"],
                "published Hugging Face file",
            )
            expected.add(relative.name)
        exact_flat_files(target_root, expected)
        require(
            (target_root / "README.md").read_bytes()
            == rendered_cards[dataset_name],
            f"published dataset card differs: {target_root}",
        )


@contextmanager
def output_release_lock(output_root: Path):
    lock_path = output_root.parent / f".{output_root.name}.siraj-hf.lock"
    flags = (
        os.O_RDWR
        | os.O_CREAT
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    descriptor = os.open(lock_path, flags, 0o600)
    try:
        metadata = os.fstat(descriptor)
        require(
            stat.S_ISREG(metadata.st_mode),
            f"Hugging Face release lock is not a regular file: {lock_path}",
        )
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def prepare_generation_root(
    output_root: Path,
    generation_root: Path,
) -> None:
    require(
        generation_root.parent.resolve() == output_root.parent.resolve(),
        "Hugging Face generation root must share the output parent",
    )
    require(
        not generation_root.is_symlink(),
        f"generation root must not be a symlink: {generation_root}",
    )
    generation_root.mkdir(exist_ok=True)
    require(
        generation_root.is_dir() and not generation_root.is_symlink(),
        f"invalid Hugging Face generation root: {generation_root}",
    )


def managed_sidecar_target(
    sidecar: Path,
    generation_root: Path,
) -> tuple[str, Path]:
    require(
        sidecar.is_symlink(),
        f"unsafe Hugging Face pointer sidecar: {sidecar}",
    )
    link = os.readlink(sidecar)
    return link, managed_link_target(
        link,
        sidecar.parent,
        generation_root,
        f"Hugging Face pointer sidecar {sidecar}",
    )


def managed_link_target(
    link: str,
    link_parent: Path,
    generation_root: Path,
    description: str,
) -> Path:
    raw_target = Path(link)
    target = (
        raw_target
        if raw_target.is_absolute()
        else link_parent / raw_target
    )
    target = Path(os.path.abspath(target))
    managed_root = Path(os.path.abspath(generation_root))
    require(
        target.parent == managed_root,
        f"{description} targets outside the managed generation root",
    )
    require(
        target.is_dir() and not target.is_symlink(),
        f"{description} targets an invalid generation",
    )
    return target


def publication_journal_path(output_root: Path) -> Path:
    return output_root.parent / f".{output_root.name}.siraj-hf-journal.json"


def write_publication_journal(
    output_root: Path,
    previous_link: str | None,
    staged_link: str,
) -> None:
    path = publication_journal_path(output_root)
    payload = json.dumps(
        {
            "previous_link": previous_link,
            "staged_link": staged_link,
            "version": 1,
        },
        allow_nan=False,
        sort_keys=True,
    ).encode("utf-8") + b"\n"
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    descriptor = os.open(path, flags, 0o600)
    try:
        written = 0
        while written < len(payload):
            count = os.write(descriptor, payload[written:])
            require(count > 0, f"failed to write publication journal: {path}")
            written += count
        os.fsync(descriptor)
    except BaseException:
        os.close(descriptor)
        descriptor = -1
        path.unlink(missing_ok=True)
        sync_directory(output_root.parent)
        raise
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    sync_directory(output_root.parent)


def load_publication_journal(
    output_root: Path,
    generation_root: Path,
) -> dict | None:
    path = publication_journal_path(output_root)
    if not os.path.lexists(path):
        return None
    require(
        path.is_file() and not path.is_symlink(),
        f"unsafe Hugging Face publication journal: {path}",
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    require(
        isinstance(payload, dict)
        and set(payload) == {"previous_link", "staged_link", "version"}
        and payload["version"] == 1
        and (
            payload["previous_link"] is None
            or isinstance(payload["previous_link"], str)
        )
        and isinstance(payload["staged_link"], str),
        f"invalid Hugging Face publication journal: {path}",
    )
    staged_generation = managed_link_target(
        payload["staged_link"],
        output_root.parent,
        generation_root,
        "Hugging Face journal staged pointer",
    )
    previous_generation = None
    if payload["previous_link"] is not None:
        previous_generation = managed_link_target(
            payload["previous_link"],
            output_root.parent,
            generation_root,
            "Hugging Face journal previous pointer",
        )
    return {
        **payload,
        "path": path,
        "previous_generation": previous_generation,
        "staged_generation": staged_generation,
    }


def clear_publication_journal(output_root: Path) -> None:
    path = publication_journal_path(output_root)
    require(
        path.is_file() and not path.is_symlink(),
        f"unsafe Hugging Face publication journal: {path}",
    )
    path.unlink()
    sync_directory(output_root.parent)


def recover_publication_journal(
    output_root: Path,
    generation_root: Path,
) -> Path | None:
    journal = load_publication_journal(output_root, generation_root)
    if journal is None:
        return None
    current = referenced_generation(output_root, generation_root)
    allowed = {journal["staged_generation"].resolve()}
    if journal["previous_generation"] is not None:
        allowed.add(journal["previous_generation"].resolve())
    require(
        current is None or current[1] in allowed,
        "journaled Hugging Face publication pointer changed unexpectedly",
    )
    if journal["previous_link"] is None:
        if current is not None:
            output_root.unlink()
            sync_directory(output_root.parent)
    else:
        rollback = output_root.parent / (
            f".{output_root.name}.rollback-{uuid.uuid4().hex}"
        )
        rollback.symlink_to(journal["previous_link"])
        sync_directory(output_root.parent)
        os.replace(rollback, output_root)
        sync_directory(output_root.parent)
        restored = referenced_generation(output_root, generation_root)
        require(
            restored is not None
            and restored[0] == journal["previous_link"]
            and restored[1] == journal["previous_generation"].resolve(),
            "journaled Hugging Face rollback did not restore its generation",
        )
    clear_publication_journal(output_root)
    return journal["staged_generation"]


def recover_output_release_state(
    output_root: Path,
    generation_root: Path,
) -> None:
    pattern = re.compile(
        rf"\.{re.escape(output_root.name)}\."
        r"(pointer|rollback)-[0-9a-f]{32}\Z"
    )
    sidecars = []
    for child in output_root.parent.iterdir():
        match = pattern.fullmatch(child.name)
        if match is None:
            continue
        link, target = managed_sidecar_target(child, generation_root)
        sidecars.append(
            {
                "kind": match.group(1),
                "path": child,
                "link": link,
                "target": target,
            }
        )
    rollbacks = [
        record for record in sidecars if record["kind"] == "rollback"
    ]
    require(
        len(rollbacks) <= 1,
        "multiple Hugging Face rollback sidecars require manual recovery",
    )

    if rollbacks:
        rollback = rollbacks[0]
        rejected = referenced_generation(output_root, generation_root)
        os.replace(rollback["path"], output_root)
        sync_directory(output_root.parent)
        restored = referenced_generation(output_root, generation_root)
        require(
            restored is not None
            and restored[0] == rollback["link"]
            and restored[1] == rollback["target"].resolve(),
            "Hugging Face rollback recovery did not restore its generation",
        )
        if rejected is not None and rejected[1] != restored[1]:
            remove_generation_if_unreferenced(
                output_root,
                generation_root,
                rejected[1],
            )

    stale_pointers = [
        record for record in sidecars if record["kind"] == "pointer"
    ]
    for pointer in stale_pointers:
        pointer["path"].unlink()
    if stale_pointers:
        sync_directory(output_root.parent)
    for pointer in stale_pointers:
        remove_generation_if_unreferenced(
            output_root,
            generation_root,
            pointer["target"],
        )


@contextmanager
def managed_output_release_lock(
    output_root: Path,
    generation_root: Path,
):
    with output_release_lock(output_root):
        prepare_generation_root(output_root, generation_root)
        staged = recover_publication_journal(output_root, generation_root)
        recover_output_release_state(output_root, generation_root)
        if staged is not None:
            remove_generation_if_unreferenced(
                output_root,
                generation_root,
                staged,
            )
        referenced_generation(output_root, generation_root)
        try:
            yield
        finally:
            staged = recover_publication_journal(
                output_root,
                generation_root,
            )
            recover_output_release_state(output_root, generation_root)
            if staged is not None:
                remove_generation_if_unreferenced(
                    output_root,
                    generation_root,
                    staged,
                )
            referenced_generation(output_root, generation_root)


def referenced_generation(
    output_root: Path,
    generation_root: Path,
) -> tuple[str, Path] | None:
    if not os.path.lexists(output_root):
        return None
    require(
        output_root.is_symlink(),
        "existing Hugging Face output must be a managed generation "
        f"symlink; move the legacy directory aside first: {output_root}",
    )
    link = os.readlink(output_root)
    generation = managed_link_target(
        link,
        output_root.parent,
        generation_root,
        f"existing Hugging Face pointer {output_root}",
    )
    return link, generation


def remove_generation_if_unreferenced(
    output_root: Path,
    generation_root: Path,
    generation: Path,
) -> None:
    current = referenced_generation(output_root, generation_root)
    if current is not None and current[1] == generation.resolve():
        return
    if generation.exists():
        require(
            generation.is_dir() and not generation.is_symlink(),
            f"unsafe Hugging Face generation: {generation}",
        )
        shutil.rmtree(generation)


def cleanup_unreferenced_generations(
    output_root: Path,
    generation_root: Path,
    keep: set[Path] | None = None,
) -> None:
    if not generation_root.exists():
        return
    keep_resolved = {path.resolve() for path in (keep or set())}
    current = referenced_generation(output_root, generation_root)
    if current is not None:
        keep_resolved.add(current[1])
    for child in generation_root.iterdir():
        require(
            child.is_dir() and not child.is_symlink(),
            f"unexpected Hugging Face generation entry: {child}",
        )
        if child.resolve() not in keep_resolved:
            shutil.rmtree(child)
    sync_directory(generation_root)


def _publish_generation_locked(
    output_root: Path,
    generation_root: Path,
    generation: Path,
    validate,
) -> None:
    require(
        generation.resolve().parent == generation_root.resolve()
        and generation.is_dir()
        and not generation.is_symlink(),
        f"unsafe Hugging Face generation: {generation}",
    )
    previous = referenced_generation(output_root, generation_root)
    previous_link = previous[0] if previous is not None else None
    previous_generation = previous[1] if previous is not None else None
    staged_link = os.path.relpath(generation, start=output_root.parent)
    write_publication_journal(
        output_root,
        previous_link,
        staged_link,
    )
    pointer = output_root.parent / (
        f".{output_root.name}.pointer-{uuid.uuid4().hex}"
    )
    pointer.symlink_to(staged_link)
    try:
        os.replace(pointer, output_root)
        sync_directory(output_root.parent)
        validate()
    except BaseException:
        pointer.unlink(missing_ok=True)
        try:
            current = referenced_generation(output_root, generation_root)
            if previous_link is None:
                if current is not None and current[1] == generation.resolve():
                    output_root.unlink()
            else:
                rollback = output_root.parent / (
                    f".{output_root.name}.rollback-{uuid.uuid4().hex}"
                )
                rollback.symlink_to(previous_link)
                sync_directory(output_root.parent)
                os.replace(rollback, output_root)
            sync_directory(output_root.parent)
            clear_publication_journal(output_root)
        finally:
            remove_generation_if_unreferenced(
                output_root,
                generation_root,
                generation,
            )
        raise
    current = referenced_generation(output_root, generation_root)
    require(
        current is not None and current[1] == generation.resolve(),
        "published Hugging Face pointer changed during validation",
    )
    clear_publication_journal(output_root)
    if previous_generation is not None and previous_generation != generation:
        remove_generation_if_unreferenced(
            output_root,
            generation_root,
            previous_generation,
        )
    sync_directory(generation_root)


def publish_generation(
    output_root: Path,
    generation_root: Path,
    generation: Path,
    validate,
) -> None:
    with managed_output_release_lock(output_root, generation_root):
        _publish_generation_locked(
            output_root,
            generation_root,
            generation,
            validate,
        )


def build_releases(
    root: Path,
    output_root: Path,
    processing_revision: str,
    manifest: dict | None = None,
    repository_validator=None,
    card_templates: dict[str, bytes] | None = None,
) -> None:
    manifest = manifest or load_manifest()
    output_root = output_root.expanduser().absolute()
    output_root.parent.mkdir(parents=True, exist_ok=True)
    require(
        output_root != root and not output_root.is_relative_to(root),
        "release output must be outside the processing repository",
    )
    require(
        len(processing_revision) == 40
        and all(
            character in "0123456789abcdef"
            for character in processing_revision
        ),
        f"invalid captured processing revision: {processing_revision}",
    )
    if card_templates is not None:
        require(
            set(card_templates) == set(RELEASES),
            "explicit card template set differs from release set",
        )
    generation_root = output_root.parent / (
        f".{output_root.name}.siraj-hf-generations"
    )
    with managed_output_release_lock(output_root, generation_root):
        _build_releases_locked(
            root,
            output_root,
            processing_revision,
            manifest,
            repository_validator,
            card_templates,
        )


def _build_releases_locked(
    root: Path,
    output_root: Path,
    processing_revision: str,
    manifest: dict,
    repository_validator,
    card_templates: dict[str, bytes] | None,
) -> None:
    generation_root = output_root.parent / (
        f".{output_root.name}.siraj-hf-generations"
    )
    require(
        not generation_root.is_symlink(),
        f"generation root must not be a symlink: {generation_root}",
    )
    generation_root.mkdir(exist_ok=True)
    cleanup_unreferenced_generations(output_root, generation_root)
    generation = generation_root / uuid.uuid4().hex
    generation.mkdir()
    rendered_cards = {}
    try:
        for dataset_name, (directory, card) in RELEASES.items():
            target_root = generation / directory
            target_root.mkdir()
            dataset = manifest["outputs"]["datasets"][dataset_name]
            dataset_directory = Path(card).parent
            expected = {"README.md"}
            for record in dataset["partitions"].values():
                relative = safe_relative_path(record["path"])
                require(
                    relative.parent == dataset_directory
                    and relative.suffix == ".parquet"
                    and not relative.name.endswith("-full.parquet"),
                    f"unsafe curated release path: {relative}",
                )
                require(
                    relative.name not in expected,
                    f"duplicate curated release filename: {relative.name}",
                )
                copy_manifest_parquet(
                    root / relative,
                    target_root / relative.name,
                    record,
                    dataset["arrow_schemas"]["curated"],
                )
                expected.add(relative.name)
            card_bytes = (
                card_templates[dataset_name]
                if card_templates is not None
                else git_blob_bytes(root, processing_revision, card)
            )
            rendered_cards[dataset_name] = render_card(
                card_bytes,
                target_root / "README.md",
                card,
                dataset_directory.as_posix(),
            )
            exact_flat_files(target_root, expected)
        verify_release_tree(generation, manifest, rendered_cards)
        sync_directory(generation)
        def validate_publication() -> None:
            verify_release_tree(
                output_root,
                manifest,
                rendered_cards,
            )
            if repository_validator is not None:
                repository_validator()

        _publish_generation_locked(
            output_root,
            generation_root,
            generation,
            validate_publication,
        )
        cleanup_unreferenced_generations(output_root, generation_root)
    except BaseException:
        remove_generation_if_unreferenced(
            output_root,
            generation_root,
            generation,
        )
        raise


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    processing_commit = require_clean_head(root)
    manifest = load_manifest()
    subprocess.run(
        [sys.executable, str(root / "scripts/verify_outputs.py")],
        check=True,
        timeout=900,
    )
    require(
        require_clean_head(root) == processing_commit,
        "processing HEAD changed during release verification",
    )
    build_releases(
        root,
        args.output,
        processing_commit,
        manifest=manifest,
        repository_validator=lambda: require(
            require_clean_head(root) == processing_commit,
            "processing HEAD changed during Hugging Face staging",
        ),
    )
    print(
        f"published three exact cards-plus-curated-Parquet releases through "
        f"the atomic generation pointer {args.output}"
    )


if __name__ == "__main__":
    main()
