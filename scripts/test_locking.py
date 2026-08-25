#!/usr/bin/env python3
from __future__ import annotations

import multiprocessing as mp
import os
import re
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
