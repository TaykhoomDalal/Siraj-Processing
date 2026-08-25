#!/usr/bin/env python3
from __future__ import annotations

import multiprocessing as mp
import json
import os
import re
import signal
import shutil
import subprocess
import unittest
from pathlib import Path

import build_hf_release as hf
import release


ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / ".siraj-concurrency-tests"


def release_publisher(
    staging: Path,
    relative: Path,
    entered,
    allowed,
    done,
    errors,
) -> None:
    try:
        def validate() -> None:
            if entered is not None:
                entered.set()
                if not allowed.wait(20):
                    raise RuntimeError("timed out waiting to finish publication")

        release.release_transaction(staging, [relative], [], validate)
        done.set()
    except BaseException as error:
        errors.put(repr(error))


def release_reader(done, errors) -> None:
    try:
        with release.repository_release_lock(recover=True):
            done.set()
    except BaseException as error:
        errors.put(repr(error))


def hf_publisher(
    output: Path,
    generations: Path,
    generation: Path,
    entered,
    allowed,
    done,
    errors,
) -> None:
    try:
        def validate() -> None:
            if entered is not None:
                entered.set()
                if not allowed.wait(20):
                    raise RuntimeError("timed out waiting to finish HF publication")

        hf.publish_generation(output, generations, generation, validate)
        done.set()
    except BaseException as error:
        errors.put(repr(error))


def hf_rollback_crasher(
    output: Path,
    generations: Path,
    generation: Path,
    entered,
) -> None:
    original_replace = os.replace

    def interrupt_rollback(source, target) -> None:
        if ".rollback-" in Path(source).name:
            entered.set()
            os.kill(os.getpid(), signal.SIGKILL)
        original_replace(source, target)

    hf.os.replace = interrupt_rollback

    def reject() -> None:
        raise RuntimeError("simulated publication rejection")

    hf.publish_generation(output, generations, generation, reject)


def hf_journal_crasher(
    output: Path,
    generations: Path,
    generation: Path,
    phase: str,
    entered,
) -> None:
    original_replace = os.replace

    def interrupt_after_replace(source, target) -> None:
        original_replace(source, target)
        if (
            phase == "after-replace"
            and Path(target) == output
            and ".pointer-" in Path(source).name
        ):
            entered.set()
            os.kill(os.getpid(), signal.SIGKILL)

    hf.os.replace = interrupt_after_replace

    def validate() -> None:
        if phase == "validation":
            entered.set()
            os.kill(os.getpid(), signal.SIGKILL)

    hf.publish_generation(output, generations, generation, validate)


class LockingTests(unittest.TestCase):
    def setUp(self) -> None:
        release.recover_release_transaction()
        shutil.rmtree(WORKSPACE, ignore_errors=True)
        WORKSPACE.mkdir()

    def tearDown(self) -> None:
        release.recover_release_transaction()
        shutil.rmtree(WORKSPACE, ignore_errors=True)
        for name in (
            "locking-test.parquet",
            "locking-reader-test.parquet",
        ):
            (ROOT / "MPRA" / name).unlink(missing_ok=True)

    def test_release_publishers_and_reader_serialize(self) -> None:
        context = mp.get_context("spawn")
        relative = Path("MPRA/locking-test.parquet")
        target = ROOT / relative
        target.write_bytes(b"old")
        stage_a = WORKSPACE / "release-a"
        stage_b = WORKSPACE / "release-b"
        for staging, payload in ((stage_a, b"A"), (stage_b, b"B")):
            path = staging / relative
            path.parent.mkdir(parents=True)
            path.write_bytes(payload)

        entered = context.Event()
        allowed = context.Event()
        first_done = context.Event()
        second_done = context.Event()
        reader_done = context.Event()
        errors = context.Queue()
        first = context.Process(
            target=release_publisher,
            args=(
                stage_a,
                relative,
                entered,
                allowed,
                first_done,
                errors,
            ),
        )
        first.start()
        self.assertTrue(entered.wait(10))

        second = context.Process(
            target=release_publisher,
            args=(
                stage_b,
                relative,
                None,
                None,
                second_done,
                errors,
            ),
        )
        reader = context.Process(
            target=release_reader,
            args=(reader_done, errors),
        )
        second.start()
        reader.start()
        self.assertFalse(second_done.wait(1.0))
        self.assertFalse(reader_done.wait(1.0))
        self.assertEqual(target.read_bytes(), b"A")
        self.assertTrue(release.TRANSACTION_JOURNAL.is_file())

        allowed.set()
        for process in (first, second, reader):
            process.join(10)
            self.assertEqual(process.exitcode, 0)
        self.assertTrue(first_done.is_set())
        self.assertTrue(second_done.is_set())
        self.assertTrue(reader_done.is_set())
        self.assertEqual(target.read_bytes(), b"B")
        self.assertFalse(release.TRANSACTION_ROOT.exists())
        self.assertTrue(errors.empty())

    def test_hf_publishers_preserve_referenced_generation(self) -> None:
        context = mp.get_context("spawn")
        output = WORKSPACE / "hf-output"
        generations = WORKSPACE / "hf-generations"
        generations.mkdir()
        generation_a = generations / "a"
        generation_b = generations / "b"
        generation_a.mkdir()
        generation_b.mkdir()

        entered = context.Event()
        allowed = context.Event()
        first_done = context.Event()
        second_done = context.Event()
        errors = context.Queue()
        first = context.Process(
            target=hf_publisher,
            args=(
                output,
                generations,
                generation_a,
                entered,
                allowed,
                first_done,
                errors,
            ),
        )
        first.start()
        self.assertTrue(entered.wait(10))
        second = context.Process(
            target=hf_publisher,
            args=(
                output,
                generations,
                generation_b,
                None,
                None,
                second_done,
                errors,
            ),
        )
        second.start()
        self.assertFalse(second_done.wait(1.0))
        self.assertEqual(output.resolve(), generation_a.resolve())
        self.assertTrue(generation_a.is_dir())

        allowed.set()
        for process in (first, second):
            process.join(10)
            self.assertEqual(process.exitcode, 0)
        self.assertTrue(first_done.is_set())
        self.assertTrue(second_done.is_set())
        self.assertEqual(output.resolve(), generation_b.resolve())
        self.assertTrue(generation_b.is_dir())
        hf.remove_generation_if_unreferenced(
            output,
            generations,
            generation_b,
        )
        self.assertTrue(generation_b.is_dir())
        self.assertTrue(errors.empty())

    def test_hf_lock_finally_cleans_stale_managed_pointer(self) -> None:
        output = WORKSPACE / "hf-output"
        generations = WORKSPACE / "hf-generations"
        generations.mkdir()
        generation_a = generations / "a"
        generation_b = generations / "b"
        generation_a.mkdir()
        generation_b.mkdir()
        hf.publish_generation(output, generations, generation_a, lambda: None)

        external = WORKSPACE / "external"
        external.mkdir()
        marker = external / "marker"
        marker.write_text("preserve", encoding="utf-8")
        unrelated = WORKSPACE / f".{output.name}.pointer-user"
        unrelated.symlink_to(external)
        sidecar = WORKSPACE / f".{output.name}.pointer-{'1' * 32}"
        with hf.managed_output_release_lock(output, generations):
            sidecar.symlink_to(
                os.path.relpath(generation_b, start=output.parent)
            )

        self.assertEqual(output.resolve(), generation_a.resolve())
        self.assertTrue(generation_a.is_dir())
        self.assertFalse(generation_b.exists())
        self.assertTrue(unrelated.is_symlink())
        self.assertEqual(marker.read_text(encoding="utf-8"), "preserve")
        self.assertFalse(os.path.lexists(sidecar))

    def test_hf_lock_recovers_sigkill_between_rollback_and_pointer_replace(
        self,
    ) -> None:
        context = mp.get_context("spawn")
        output = WORKSPACE / "hf-output"
        generations = WORKSPACE / "hf-generations"
        generations.mkdir()
        accepted = generations / "accepted"
        rejected = generations / "rejected"
        accepted.mkdir()
        rejected.mkdir()
        hf.publish_generation(output, generations, accepted, lambda: None)

        entered = context.Event()
        process = context.Process(
            target=hf_rollback_crasher,
            args=(output, generations, rejected, entered),
        )
        process.start()
        self.assertTrue(entered.wait(10))
        process.join(10)
        self.assertEqual(process.exitcode, -signal.SIGKILL)
        self.assertEqual(output.resolve(), rejected.resolve())
        rollbacks = list(
            WORKSPACE.glob(f".{output.name}.rollback-*")
        )
        self.assertEqual(len(rollbacks), 1)
        self.assertEqual(rollbacks[0].resolve(), accepted.resolve())

        with hf.managed_output_release_lock(output, generations):
            self.assertEqual(output.resolve(), accepted.resolve())
            self.assertTrue(accepted.is_dir())
            self.assertFalse(rejected.exists())
            hf.cleanup_unreferenced_generations(output, generations)
            self.assertTrue(accepted.is_dir())
        self.assertFalse(os.path.lexists(rollbacks[0]))

    def test_hf_journal_recovers_first_and_replacement_crashes(self) -> None:
        context = mp.get_context("spawn")
        for phase in ("after-replace", "validation"):
            for has_previous in (False, True):
                with self.subTest(
                    phase=phase,
                    has_previous=has_previous,
                ):
                    suffix = f"{phase}-{has_previous}"
                    output = WORKSPACE / f"hf-output-{suffix}"
                    generations = WORKSPACE / f"hf-generations-{suffix}"
                    generations.mkdir()
                    accepted = generations / "accepted"
                    staged = generations / "staged"
                    if has_previous:
                        accepted.mkdir()
                        hf.publish_generation(
                            output,
                            generations,
                            accepted,
                            lambda: None,
                        )
                    staged.mkdir()
                    entered = context.Event()
                    process = context.Process(
                        target=hf_journal_crasher,
                        args=(
                            output,
                            generations,
                            staged,
                            phase,
                            entered,
                        ),
                    )
                    process.start()
                    self.assertTrue(entered.wait(10))
                    process.join(10)
                    self.assertEqual(
                        process.exitcode,
                        -signal.SIGKILL,
                    )
                    self.assertEqual(output.resolve(), staged.resolve())
                    journal_path = hf.publication_journal_path(output)
                    journal = json.loads(
                        journal_path.read_text(encoding="utf-8")
                    )
                    self.assertEqual(
                        journal["previous_link"] is not None,
                        has_previous,
                    )

                    with hf.managed_output_release_lock(
                        output,
                        generations,
                    ):
                        if has_previous:
                            self.assertEqual(
                                output.resolve(),
                                accepted.resolve(),
                            )
                            self.assertTrue(accepted.is_dir())
                        else:
                            self.assertFalse(os.path.lexists(output))
                        self.assertFalse(staged.exists())
                        hf.cleanup_unreferenced_generations(
                            output,
                            generations,
                        )
                    self.assertFalse(journal_path.exists())
                    self.assertFalse(
                        list(
                            WORKSPACE.glob(
                                f".{output.name}.pointer-*"
                            )
                        )
                    )
                    self.assertFalse(
                        list(
                            WORKSPACE.glob(
                                f".{output.name}.rollback-*"
                            )
                        )
                    )

    def test_hf_lock_rejects_nonlink_managed_sidecars(self) -> None:
        output = WORKSPACE / "hf-output"
        generations = WORKSPACE / "hf-generations"
        generations.mkdir()
        sidecar = WORKSPACE / (
            f".{output.name}.pointer-{'3' * 32}"
        )
        sidecar.write_text("preserve", encoding="utf-8")
        with self.assertRaisesRegex(
            RuntimeError,
            "unsafe Hugging Face pointer sidecar",
        ):
            with hf.managed_output_release_lock(output, generations):
                pass
        self.assertEqual(sidecar.read_text(encoding="utf-8"), "preserve")

    def test_hf_lock_rejects_outside_pointer_and_rollback_links(self) -> None:
        external = WORKSPACE / "external"
        external.mkdir()
        marker = external / "marker"
        marker.write_text("preserve", encoding="utf-8")
        for kind in ("pointer", "rollback"):
            with self.subTest(kind=kind):
                output = WORKSPACE / f"hf-output-{kind}"
                generations = WORKSPACE / f"hf-generations-{kind}"
                generations.mkdir()
                accepted = generations / "accepted"
                accepted.mkdir()
                hf.publish_generation(
                    output,
                    generations,
                    accepted,
                    lambda: None,
                )
                sidecar = WORKSPACE / (
                    f".{output.name}.{kind}-{'4' * 32}"
                )
                sidecar.symlink_to(external)
                with self.assertRaisesRegex(
                    RuntimeError,
                    "outside the managed generation root",
                ):
                    with hf.managed_output_release_lock(
                        output,
                        generations,
                    ):
                        pass
                self.assertEqual(output.resolve(), accepted.resolve())
                self.assertTrue(sidecar.is_symlink())
                self.assertEqual(
                    marker.read_text(encoding="utf-8"),
                    "preserve",
                )
                sidecar.unlink()

    def test_hf_lock_rejects_symlinked_generation_target(self) -> None:
        output = WORKSPACE / "hf-output"
        generations = WORKSPACE / "hf-generations"
        generations.mkdir()
        external = WORKSPACE / "external"
        external.mkdir()
        escaped = generations / "escaped"
        escaped.symlink_to(external, target_is_directory=True)
        sidecar = WORKSPACE / (
            f".{output.name}.rollback-{'5' * 32}"
        )
        sidecar.symlink_to(
            os.path.relpath(escaped, start=output.parent)
        )
        with self.assertRaisesRegex(
            RuntimeError,
            "invalid generation",
        ):
            with hf.managed_output_release_lock(output, generations):
                pass
        self.assertTrue(sidecar.is_symlink())
        self.assertTrue(escaped.is_symlink())
        self.assertTrue(external.is_dir())

    def test_hf_lock_rejects_nested_public_and_sidecar_targets(self) -> None:
        for kind in ("public", "pointer", "rollback"):
            with self.subTest(kind=kind):
                output = WORKSPACE / f"hf-output-{kind}"
                generations = WORKSPACE / f"hf-generations-{kind}"
                generations.mkdir()
                generation = generations / "generation"
                nested = generation / "nested"
                nested.mkdir(parents=True)
                if kind == "public":
                    output.symlink_to(
                        os.path.relpath(nested, start=output.parent)
                    )
                else:
                    sidecar = WORKSPACE / (
                        f".{output.name}.{kind}-{'6' * 32}"
                    )
                    sidecar.symlink_to(
                        os.path.relpath(nested, start=output.parent)
                    )
                with self.assertRaisesRegex(
                    RuntimeError,
                    "outside the managed generation root",
                ):
                    with hf.managed_output_release_lock(
                        output,
                        generations,
                    ):
                        pass
                self.assertTrue(nested.is_dir())

    def test_card_templates_are_stable_and_head_blobs_are_exact(self) -> None:
        head = subprocess.check_output(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
            text=True,
        ).strip()
        commit_url = re.compile(
            rf"{re.escape(hf.REPOSITORY_URL)}/"
            r"(?:tree|blob)/[0-9a-f]{40}/"
        )
        for dataset_name, (_, card) in hf.RELEASES.items():
            source = (ROOT / card).read_bytes()
            target = WORKSPACE / f"{dataset_name}.md"
            rendered = hf.render_card(
                source,
                target,
                card,
                Path(card).parent.as_posix(),
            )
            self.assertEqual(rendered, source)
            self.assertNotRegex(rendered.decode("utf-8"), commit_url)
            self.assertEqual(
                hf.git_blob_bytes(ROOT, head, card),
                subprocess.check_output(
                    ["git", "-C", str(ROOT), "show", f"{head}:{card}"]
                ),
            )


if __name__ == "__main__":
    unittest.main()
